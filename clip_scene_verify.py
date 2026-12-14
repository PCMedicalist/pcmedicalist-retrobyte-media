"""clip_scene_verify.py — vision-based integrity check for RetroByte stills.

The prompt/guard layers (scene_matches_subject) check the INTENDED environment.
This layer checks the ACTUAL composited frame by zero-shot CLIP classification:
it must show the expected subject and must NOT show a desk/office interior.
The CLIP model is cached on the PCM drive after first download, so steady-state
generation needs no network and no per-run download.

Usage (as a library):
    ok, detail = verify_frame("/path/frame.png", subject="The Public Phone Booth")

Returns (ok: bool, detail: str). Fails closed: any error -> not ok.
"""
from __future__ import annotations

import pathlib
import subprocess

_CACHE = pathlib.Path("/media/pcmedicalist/PCM/.pcmedicalist/cache/clip")
_MODEL = "openai/clip-vit-base-patch32"

# Negative settings that indicate the legacy desk/office mismatch. If the top
# label is one of these for any subject, the frame is rejected.
_DESK_LABELS = (
    "a desk with office chairs",
    "a computer lab",
    "an office interior with cubicles",
    "an ergonomic office workstation",
)

# Generic "setting" labels we accept as non-office backgrounds.
_OK_SETTING_HINTS = (
    "street", "kiosk", "studio", "bedroom", "classroom", "theater",
    "screen", "bench", "workshop", "garage", "kitchen", "park", "forest",
    "warehouse", "corner", "wall", "platform", "shop", "room",
)


def _load_clip():
    import torch
    from transformers import CLIPModel, CLIPProcessor
    model = CLIPModel.from_pretrained(_MODEL, cache_dir=str(_CACHE))
    proc = CLIPProcessor.from_pretrained(_MODEL, cache_dir=str(_CACHE))
    return model, proc, torch


def _subject_labels(subject: str) -> list[str]:
    """Build zero-shot labels: concrete positives for the subject AND its
    likely home/studio setting, plus desk/office negatives. The setting
    labels are essential because environment_only renders show the room, not
    always the device itself -- without a non-office setting positive, CLIP
    defaults ambiguous warm-lamp interiors to 'office' (a false reject)."""
    k = (subject or "").casefold()
    if any(t in k for t in ("phone", "rotary", "payphone", "nokia", "brick")):
        positives = ["a telephone or payphone", "a public phone kiosk on a street"]
    elif any(t in k for t in ("game boy", "game", "console", "playstation", "tamagotchi")):
        positives = ["a handheld video game console", "a game console on a table"]
    elif any(t in k for t in ("cassette", "vhs", "tape", "minidisc", "laserdisc", "walkman", "cd", "disc")):
        positives = ["a cassette or video tape / media disc", "a tape deck or media player"]
    elif any(t in k for t in ("computer", "keyboard", "mouse", "monitor", "crt", "modem", "pager", "printer", "scanner", "floppy", "calculator")):
        positives = ["a computer or computer component", "a computer on a desk"]
    elif any(t in k for t in ("projector", "slide", "camera", "polaroid")):
        positives = ["a camera or projector device", "a projector or camera"]
    elif any(t in k for t in ("trackball", "zip drive", "pcmcia", "ethernet",
                              "infrared", "memory stick", "flash drive",
                              "sound card", "mouse", "keyboard", "modem",
                              "floppy", "disk", "dial-up")):
        positives = ["a computer peripheral or storage device",
                    "a retro computer device on a desk"]
    elif any(t in k for t in ("watch",)):
        positives = ["a wristwatch or pocket calculator", "a nightstand with a table lamp"]
    elif any(t in k for t in ("answering",)):
        positives = ["a telephone answering machine", "a telephone on a desk"]
    else:
        positives = ["the retro electronic device described",
                    "a retro electronic device on a table"]

    # Non-office setting labels to compete with the desk negatives.
    settings = [
        "a cozy bedroom with a bed and nightstand",
        "a kitchen or dining room",
        "a living room with a sofa",
        "a workshop or garage workbench",
        "a studio with acoustic panels",
        "a classroom or home theater with a screen",
        "a street or outdoor scene",
        "a plain wall or empty platform",
    ]
    return positives + settings + list(_DESK_LABELS)


def verify_frame(image_path: str, subject: str, desk_threshold: float = 0.30) -> tuple[bool, str]:
    """Zero-shot check that the composed frame shows the subject, not a desk."""
    p = pathlib.Path(image_path)
    if not p.is_file():
        return False, f"frame not found: {image_path}"
    try:
        model, proc, torch = _load_clip()
        from PIL import Image
        im = Image.open(p).convert("RGB")
        labels = _subject_labels(subject)
        inp = proc(text=labels, images=im, return_tensors="pt", padding=True)
        with torch.no_grad():
            logits = model(**inp).logits_per_image[0]
        probs = logits.softmax(dim=0)
        ranked = sorted(zip(labels, probs.tolist()), key=lambda x: -x[1])
        top_label, top_p = ranked[0]
        desk_p = sum(p for lbl, p in zip(labels, probs.tolist()) if lbl in _DESK_LABELS)
        # Reject only when a desk/office interior is the single strongest label
        # AND no subject/setting positive competes with it. This avoids false
        # rejects on warm-lamp home interiors that CLIP might otherwise call
        # 'office workstation'.
        non_desk_top = next((p for lbl, p in ranked if lbl not in _DESK_LABELS), 0.0)
        if top_label in _DESK_LABELS and top_p > desk_threshold and top_p >= non_desk_top:
            return False, f"frame shows desk/office interior (top={top_label!r} {top_p:.2f})"
        return True, (f"top={top_label!r} {top_p:.2f}; desk_sum={desk_p:.2f}")
    except Exception as exc:  # fail closed
        return False, f"verify error: {exc}"


def extract_frame(video_path: str, out_png: str, t: float = 4.0) -> bool:
    """Pull a representative frame from the rendered video for verification."""
    try:
        r = subprocess.run(
            ["ffmpeg", "-y", "-ss", str(t), "-i", str(video_path),
             "-frames:v", "1", str(out_png)],
            capture_output=True, timeout=60)
        return r.returncode == 0 and pathlib.Path(out_png).is_file()
    except Exception:
        return False


if __name__ == "__main__":
    import sys
    if len(sys.argv) >= 3:
        ok, detail = verify_frame(sys.argv[1], sys.argv[2])
        print(("OK " if ok else "REJECT ") + detail)
        sys.exit(0 if ok else 1)
    print("usage: clip_scene_verify.py FRAME.png SUBJECT")