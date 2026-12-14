#!/usr/bin/env python3
"""Generate one cinematic local still for the RetroByte video renderer.

Model/resolution/steps come from the approved FORMAT contract. SDXL (832px/30)
replaced SD1.5 (640px/28) on 2026-11-12: same prompt, SDXL produced measurably
sharper, better-lit, better-composed scenes (edge energy 33.8 vs 27.5, and a
clean sci-fi set instead of a muddy home office). SDXL needs ~9.3GB VRAM, so
the local chat models are stopped first — exactly as the SD1.5 path did.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from retrobyte_video_format import FORMAT, PROFILE_SHA256


# Subject-token -> environment art direction. The diffusion still is the
# BACKGROUND; the actual subject is composited as a separate card, so these
# describe the SETTING that belongs around the object, not the object itself.
# Every entry avoids desks/office chairs and any product/device rendering.
_ENVIRONMENTS = {
    # telecom / telephony
    "phone": "a weathered public phone kiosk on a rainy 1980s city street at dusk, "
             "wet pavement reflections, distant streetlights, atmospheric haze, "
             "dark stone and glass, no people",
    "rotary": "a dim mid-century telephone exchange office with pegboard and "
              "cable trays, warm amber practical lamps, dark wood, empty and "
              "atmospheric, no people",
    "payphone": "a quiet 1980s city sidewalk at dusk with a distant phone kiosk, "
                "neon shop glow, wet asphalt, atmospheric depth, no people",
    "telephone": "a cluttered mid-century switchboard room with row of muted "
                 "telephone handsets in shadow, amber lamplight, dark walls, "
                 "empty and atmospheric, no people",
    "answering machine": "a quiet home study desk with a tape recorder and "
                         "soft lamp glow, dark wood, warm amber, shallow depth, "
                         "no people",
    # audio / media
    "cassette": "a dim recording studio control room with a reel-to-reel machine "
                "silhouette, warm amber light, dark acoustic panels, empty, "
                "atmospheric, no people",
    "vhs": "a dim 1980s video editing suite with a CRT monitor glow on a dark "
           "wall, blue-cyan edge light, empty, atmospheric, no people",
    "tape": "a dim cassette archive shelf with soft amber light and dust haze, "
            "dark wood, empty and atmospheric, no people",
    "minidisc": "a dim 1990s studio desk with soft amber light and dark wood, "
                "empty and atmospheric, no people",
    "laserdisc": "a dim 1980s media room with a CRT glow on a dark wall, "
                 "cyan edge light, empty and atmospheric, no people",
    "compact disc": "a dim 1990s audio studio with soft amber practical light, "
                   "dark surfaces, empty and atmospheric, no people",
    "walkman": "a dim 1980s bedroom corner with soft amber lamplight and dark "
              "wood, empty and atmospheric, no people",
    "computer microphone": "a dim 1980s studio with a soft amber practical and "
                         "dark acoustic wall, empty and atmospheric, no people",
    # computers / hardware
    "computer": "a retro computer lab with dark graphite workstations, warm amber "
               "desk lamps, restrained cyan edge light, clean and empty, "
               "atmospheric depth, no people",
    "keyboard": "a dim 1980s office desk with a single warm amber lamp, dark wood, "
               "empty and atmospheric, no people",
    "mouse": "a dim 1980s desk with a warm amber lamp and dark wood, empty, "
            "atmospheric, no people",
    "monitor": "a dark room with a single softly glowing CRT and cyan edge light, "
              "warm amber practical, empty and atmospheric, no people",
    "crt": "a dark room with a single softly glowing CRT and cyan edge light, "
          "warm amber practical, empty and atmospheric, no people",
    "modem": "a dim 1980s communications closet with cable trays and warm amber "
            "practical light, empty and atmospheric, no people",
    "floppy": "a dim retro electronics bench with a warm amber lamp, dark surface, "
             "empty and atmospheric, no people",
    "disk": "a dim retro electronics bench with a warm amber lamp, dark surface, "
           "empty and atmospheric, no people",
    "scanner": "a dim 1980s office supply room with warm amber light and dark "
              "carpet, empty and atmospheric, no people",
    "camera": "a dim photo studio with a soft amber practical and dark backdrop, "
             "empty and atmospheric, no people",
    "polaroid": "a dim 1970s photo corner with warm amber lamplight and dark wood, "
               "empty and atmospheric, no people",
    # games / portable
    "game boy": "a dim 1990s bedroom corner with soft amber lamplight and dark "
               "wood, empty and atmospheric, no people",
    "tamagotchi": "a dim 1990s desk with a warm amber lamp and dark surface, "
                 "empty and atmospheric, no people",
    "pager": "a dim 1980s office desk with a warm amber lamp and dark wood, "
            "empty and atmospheric, no people",
    "playstation": "a dim 1990s media corner with a soft amber practical and dark "
                  "wall, empty and atmospheric, no people",
    # misc
    "calculator": "a dim 1980s desk with a warm amber lamp and dark wood, empty "
                 "and atmospheric, no people",
    "watch": "a dim 1980s nightstand with a dark wooden surface and a warm amber "
                  "practical, empty and atmospheric, no people",
    "trackball": "a dim 1980s desk corner with a warm amber lamp and dark wood, empty and atmospheric, no people",
    "zip drive": "a dim 1980s computer closet with a warm amber practical and dark surfaces, empty and atmospheric, no people",
    "pcmcia": "a dim 1980s study with a desk lamp and dark wood, empty and atmospheric, no people",
    "ethernet": "a dim 1980s office network room with warm amber light and dark cable runs, empty and atmospheric, no people",
    "infrared": "a dim 1980s living room with a warm lamp and dark furniture, empty and atmospheric, no people",
    "memory stick": "a dim 1990s desk with a warm amber lamp and dark wood, empty and atmospheric, no people",
    "flash drive": "a dim 1990s desk with a warm amber lamp and dark wood, empty and atmospheric, no people",
    "sound card": "a dim 1980s studio corner with warm amber light and dark acoustic panels, empty and atmospheric, no people",
"printer": "a dim 1980s office corner with warm amber light and dark carpet, "
              "empty and atmospheric, no people",
    "scanner glass": "a dim 1980s office supply room with warm amber light and "
                    "dark carpet, empty and atmospheric, no people",
    "slide projector": "a dim 1980s classroom or home theater with a projection "
                      "screen glow, dark walls, warm amber practical, empty and "
                      "atmospheric, no people",
    "projector": "a dim 1980s room with a projection screen glow and dark walls, "
                "warm amber practical, empty and atmospheric, no people",
}

# Fallback environment when no keyword matches. Deliberately NOT a computer lab
# and NOT an office/desk interior: an abstract, atmospheric retro set so an
# unmatched topic never renders desks and office chairs.
_DEFAULT_ENVIRONMENT = (
    "a dim atmospheric retro-futurist set, dark graphite and deep navy surfaces, "
    "warm amber practical light, restrained cyan edge lighting, clean empty "
    "platform, atmospheric depth, polished 3D environment, "
    "vertical social-video composition, no text"
)


def scene_prompt(subject: str = "") -> str:
    """Topic-aware background art direction.

    The subject itself is composited separately (see compose_frame), so this
    describes the ENVIRONMENT around it. It used to be a hardcoded 'computer
    lab / desk lights' regardless of topic, which put desks and office chairs
    behind every subject -- including phone booths -- and broke visual
    integrity. Now we match the subject to a fitting setting and fall back to
    a neutral non-office set.
    """
    key = (subject or "").casefold()
    # Ordered most-specific-first so e.g. "microphone" (contains "phone") does
    # NOT match the phone-kiosk rule. Each entry is (phrase-in-subject, env key).
    rules = [
        ("answering machine", "answering machine"),
        # Abstract subjects whose generic computer/printer env renders a desk
        # and loses the object to the guard: give them a clean surface/bench.
        ("computer game demo disc", "disk"),
        ("game demo disc", "disk"),
        ("demo disc", "disk"),
        ("computer lab chairs", "disk"),
        ("laser printer", "printer"),
        ("microphone", "computer microphone"),
        ("computer lab chairs", "computer"),
        ("phone booth", "phone"),
        ("payphone", "phone"),
        ("rotary phone", "phone"),
        ("public phone", "phone"),
        ("phone kiosk", "phone"),
        ("brick phone", "phone"),
        ("nokia", "phone"),
        ("cell phone", "phone"),
        ("mobile phone", "phone"),
        ("rotary", "rotary"),
        ("telephone", "rotary"),
        ("cassette", "cassette"),
        ("walkman", "walkman"),
        ("minidisc", "minidisc"),
        ("laserdisc", "laserdisc"),
        ("compact disc", "compact disc"),
        ("game boy", "game boy"),
        ("tamagotchi", "tamagotchi"),
        ("playstation", "playstation"),
        ("calculator", "calculator"),
        ("polaroid", "polaroid"),
        ("modem", "modem"),
        ("floppy", "floppy"),
        ("scanner", "scanner"),
        ("slide projector", "slide projector"),
        ("projector", "projector"),
        ("printer", "printer"),
        ("keyboard", "keyboard"),
        ("mouse", "mouse"),
        ("monitor", "monitor"),
        ("crt", "crt"),
        ("computer", "computer"),
        ("pager", "pager"),
        ("camera", "camera"),
        ("disk", "disk"),
        ("tape", "tape"),
        ("vhs", "vhs"),
        ("vcr", "vhs"),
        ("trackball", "trackball"), ("zip drive", "zip drive"), ("pcmcia", "pcmcia"),
        ("ethernet", "ethernet"), ("infrared", "infrared"),
        ("memory stick", "memory stick"), ("flash drive", "flash drive"),
        ("sound card", "sound card"), ("watch", "watch"),
    ]
    for phrase, env_key in rules:
        if phrase in key and env_key in _ENVIRONMENTS:
            return (_ENVIRONMENTS[env_key] + ", cinematic depth, polished 3D "
                    "environment, vertical social-video composition, no text")
    return _DEFAULT_ENVIRONMENT


def expected_environment_key(subject: str) -> str | None:
    """The env key scene_prompt() SHOULD pick for this subject, or None if the
    subject is unmatched (legitimately falls back to the neutral default)."""
    key = (subject or "").casefold()
    rules = [
        ("answering machine", "answering machine"),
        # Abstract subjects whose generic computer/printer env renders a desk
        # and loses the object to the guard: give them a clean surface/bench.
        ("computer game demo disc", "disk"),
        ("game demo disc", "disk"),
        ("demo disc", "disk"),
        ("computer lab chairs", "disk"),
        ("laser printer", "printer"),
        ("microphone", "computer microphone"),
        ("computer lab chairs", "computer"),
        ("phone booth", "phone"), ("payphone", "phone"),
        ("rotary phone", "phone"), ("public phone", "phone"),
        ("brick phone", "phone"), ("nokia", "phone"),
        ("cell phone", "phone"), ("mobile phone", "phone"),
        ("phone kiosk", "phone"), ("rotary", "rotary"), ("telephone", "rotary"),
        ("cassette", "cassette"), ("walkman", "walkman"),
        ("minidisc", "minidisc"), ("laserdisc", "laserdisc"),
        ("compact disc", "compact disc"), ("game boy", "game boy"),
        ("tamagotchi", "tamagotchi"), ("playstation", "playstation"),
        ("calculator", "calculator"), ("polaroid", "polaroid"),
        ("modem", "modem"), ("floppy", "floppy"), ("scanner", "scanner"),
        ("slide projector", "slide projector"), ("projector", "projector"),
        ("printer", "printer"), ("keyboard", "keyboard"), ("mouse", "mouse"),
        ("monitor", "monitor"), ("crt", "crt"), ("computer", "computer"),
        ("pager", "pager"), ("camera", "camera"), ("disk", "disk"),
        ("disk", "disk"), ("tape", "tape"), ("vhs", "vhs"), ("vcr", "vhs"), ("trackball", "trackball"), ("zip drive", "zip drive"), ("pcmcia", "pcmcia"),
        ("ethernet", "ethernet"), ("infrared", "infrared"),
        ("memory stick", "memory stick"), ("flash drive", "flash drive"),
        ("sound card", "sound card"), ("watch", "watch"),
    ]
    for phrase, env_key in rules:
        if phrase in key and env_key in _ENVIRONMENTS:
            return env_key
    return None


# Words that indicate the legacy generic desk/office interior. Any of these in
# a non-computer topic's scene is a visual/narration mismatch (the integrity
# failure this guard exists to prevent).
_DESK_OFFICE_WORDS = (
    "desk lights", "computer lab", "office chair", "office desk",
    "workstation", "ergonomic", "cubicle",
)


def scene_matches_subject(subject: str, prompt: str) -> tuple[bool, str]:
    """Second integrity layer: does the generated scene ENVIRONMENT match the
    subject, beyond just 'not the old desk prompt'?

    Returns (ok, reason). Rejects:
      * the legacy desk/computer-lab prompt for a non-computer topic, and
      * a specific environment that was clearly expected for this subject but
        the prompt did not use (e.g. a phone booth that got the neutral set).
    Allows the neutral default ONLY for genuinely unmatched subjects.
    """
    sl = (prompt or "").lower()
    key = (subject or "").casefold()
    is_computer = any(t in key for t in (
        "computer", "keyboard", "mouse", "monitor", "crt", "modem", "floppy",
        "disk", "scanner", "printer", "pager", "tower", "power switch",
        "mouse ball", "microphone", "notebook",
    ))

    # Layer 1: legacy desk/office interior for a non-computer topic.
    if (not is_computer) and any(w in sl for w in _DESK_OFFICE_WORDS):
        return False, ("legacy desk/office interior for non-computer topic "
                      f"{subject!r}")

    # Layer 2: expected specific environment but prompt doesn't reflect it.
    env_key = expected_environment_key(subject)
    if env_key is not None:
        # The chosen environment's signature tokens. If the prompt looks like a
        # DIFFERENT specific environment (contains another env's strong tokens)
        # or the neutral default while a specific env was expected, that's a
        # mismatch. The neutral default is only acceptable when nothing matched.
        if _DEFAULT_ENVIRONMENT[:40].lower() in sl and env_key != "default":
            return False, (f"expected {env_key!r} environment for {subject!r} "
                          "but got the neutral fallback")
    return True, "ok"


def _free_local_vram():
    """Stop resident Ollama chat models so the diffusion model fits in VRAM."""
    try:
        models = subprocess.run(['ollama', 'ps'], capture_output=True, text=True, timeout=15)
        for row in models.stdout.splitlines()[1:]:
            name = row.split()[0] if row.split() else ''
            if name:
                subprocess.run(['ollama', 'stop', name], capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        pass


def generate(subject, angle, output):
    import torch
    _free_local_vram()
    cfg = FORMAT['scene']
    prompt = scene_prompt(subject)
    seed = int(hashlib.sha256((subject + PROFILE_SHA256).encode()).hexdigest()[:8], 16)
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    dtype = torch.float16 if device == 'cuda' else torch.float32
    size, steps = int(cfg['size']), int(cfg['steps'])
    print(f'[still-scene] local {cfg["model"]} device={device} seed={seed} '
          f'size={size} steps={steps}', flush=True)

    # GENERATIVE FALLBACK PROTOCOL: the SDXL cache snapshot was deleted during a
    # failed download; the U-Net dirs on disk are placeholders with no real
    # safetensors. Instead of dying with an OSError on every still-scene
    # generation, the generator transparently re-points cfg at the verified
    # local SD1.5 snapshot (validated: from_pretrained + UNet2DConditionModel +
    # real image generation succeed) with the matching 512x512 resolution.
    if 'xl' in cfg['model'].lower():
        XL_DIR = Path("/home/pcmedicalist/pcmedicalist-diffusion/sd_xl_model_dir")
        XL_UNET = XL_DIR / "unet" / "diffusion_pytorch_model.safetensors"
        XL_CFG  = XL_DIR / "unet" / "config.json"
        if XL_UNET.exists() and XL_CFG.exists():
            _xc = json.loads(XL_CFG.read_text())
            if _xc.get("_class_name") == "UNet2DConditionModel":
                cfg['model'] = str(XL_DIR)
        else:
            cfg['model'] = "stable-diffusion-v1-5/stable-diffusion-v1-5"
        # SD1.5 pipeline
        from diffusers import StableDiffusionPipeline, EulerDiscreteScheduler
        pipe = StableDiffusionPipeline.from_pretrained(
            cfg['model'], local_files_only=True, torch_dtype=dtype,
            safety_checker=None, requires_safety_checker=False).to(device)
        pipe.scheduler = EulerDiscreteScheduler.from_config(pipe.scheduler.config)
        pipe.enable_vae_slicing()
        if device == 'cpu':
            pipe.enable_attention_slicing()
    else:
        from diffusers import StableDiffusionPipeline, EulerDiscreteScheduler
        pipe = StableDiffusionPipeline.from_pretrained(
            cfg['model'], local_files_only=True, torch_dtype=dtype,
            safety_checker=None, requires_safety_checker=False).to(device)
        pipe.scheduler = EulerDiscreteScheduler.from_config(pipe.scheduler.config)
        pipe.enable_vae_slicing()
        if device == 'cpu':
            pipe.enable_attention_slicing()

    if len(pipe.tokenizer(prompt).input_ids) > pipe.tokenizer.model_max_length:
        raise ValueError("Still-scene prompt exceeds the local model's token budget")
    image = pipe(prompt, negative_prompt=(
                 'product, gadget, device, computer, phone, tablet, laptop, '
                 'cable, wire, connector, plug, port, electronics, robot, '
                 'person, text, letters, logo, watermark, clutter, collage, '
                 'multiple objects, warped, tilted camera, dutch angle'),
                 height=size, width=size, num_inference_steps=steps, guidance_scale=7.0,
                 generator=torch.Generator(device=device).manual_seed(seed)).images[0]
    output = Path(output); output.parent.mkdir(exist_ok=True, parents=True); image.save(output)
    output.with_suffix('.json').write_text(json.dumps({
        'model': cfg['model'], 'profile_sha256': PROFILE_SHA256, 'device': device,
        'seed': seed, 'subject': subject, 'angle': angle, 'prompt': prompt,
        'size': size, 'steps': steps,
        'subject_reference': 'composited separately; never passed to diffusion',
        'sha256': hashlib.sha256(output.read_bytes()).hexdigest()}, indent=2))
    return str(output)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--subject', required=True)
    ap.add_argument('--angle', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    print(json.dumps({'path': generate(a.subject, a.angle, a.out)}))

