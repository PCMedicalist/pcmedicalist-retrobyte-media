"""Stationary diffusion scene, animated avatar, grounded voice, timed captions."""
import json
import subprocess
import sys
import textwrap
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

COS = '/home/pcmedicalist/pcmedicalist/pcmedicalist-content-os'
if COS not in sys.path:
    sys.path.insert(0, COS)
from generators.video_avatar import overlay_avatar
from retrobyte_video_format import FORMAT, PROFILE_SHA256, caption_layout, title_layout, detail_layout

SIZE = (FORMAT['canvas']['width'], FORMAT['canvas']['height'])
AVATAR_BOX = tuple(FORMAT['avatar']['box'])
CAPTION_BOX = tuple(FORMAT['captions']['box'])
FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
BOLD = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'


def draw_pda(draw):
    """Interpretive PDA illustration: screen, writing panel, app keys, stylus."""
    draw.rounded_rectangle((341,450,765,1172),radius=45,fill=(3,7,12))
    draw.rounded_rectangle((325,432,749,1152),radius=40,fill=(112,119,124),outline=(198,205,209),width=5)
    draw.text((440,455),'PalmPilot',font=ImageFont.truetype(BOLD,26),fill=(23,29,33))
    draw.rounded_rectangle((358,508,716,850),radius=8,fill=(162,176,146),outline=(35,44,34),width=5)
    draw.rectangle((372,525,702,570),fill=(68,86,61))
    draw.text((385,532),'CALENDAR',font=ImageFont.truetype(BOLD,24),fill=(213,225,195))
    for index,label in enumerate(['9:00  Appointment','11:30  Write a note','14:00  Reminder']):
        y=600+index*72
        draw.text((382,y),label,font=ImageFont.truetype(FONT,23),fill=(39,55,35))
        draw.line((378,y+46,696,y+46),fill=(100,121,85),width=2)
    draw.rectangle((358,870,716,1030),fill=(72,79,82),outline=(154,162,164),width=3)
    draw.line((596,879,596,1020),fill=(146,155,159),width=2)
    draw.text((438,930),'abc',font=ImageFont.truetype(FONT,27),fill=(199,205,206))
    draw.text((629,930),'123',font=ImageFont.truetype(FONT,27),fill=(199,205,206))
    for x in [382,466,550,634]:
        draw.rounded_rectangle((x,1075,x+54,1114),radius=12,fill=(42,49,53),outline=(188,195,198),width=2)
    draw.rounded_rectangle((786,512,801,1134),radius=6,fill=(177,185,192),outline=(47,57,66),width=3)
    draw.polygon([(786,1130),(801,1130),(794,1158)],fill=(170,182,191))


def compose_frame(scene, subject, angle, output, subject_reference=None):
    canvas=Image.new('RGB',SIZE,tuple(FORMAT['colors']['background']));d=ImageDraw.Draw(canvas)
    amber=tuple(FORMAT['colors']['accent']);white=tuple(FORMAT['colors']['text']);blue=tuple(FORMAT['colors']['secondary'])
    d.text((70,110),FORMAT['copy']['header'],font=ImageFont.truetype(BOLD,35),fill=amber)
    title=subject.removeprefix('The ').upper()
    lines,title_px=title_layout(title)
    for i,line in enumerate(lines):
        d.text((64,180+i*86),line,font=ImageFont.truetype(BOLD,title_px),fill=white)
    # Diffusion owns atmosphere only. A product image is used only if the
    # topic resolver supplied a catalog-allowlisted local reference.
    im=Image.open(scene).convert('RGB').resize((800,800),Image.Resampling.LANCZOS)
    subject_visual='environment_only'
    subject_reference_sha256=None
    if subject_reference is not None:
        reference=Path(subject_reference)
        if not reference.is_file():
            raise FileNotFoundError(f'Approved subject reference is missing: {reference}')
        import hashlib
        subject_reference_sha256=hashlib.sha256(reference.read_bytes()).hexdigest()
        product=Image.open(reference).convert('RGB')
        product.thumbnail((760,700),Image.Resampling.LANCZOS)
        card=Image.new('RGB',(800,800),(8,12,18))
        card.paste(product,((800-product.width)//2,(800-product.height)//2))
        im=card
        subject_visual='allowlisted_local_reference'
    canvas.paste(im,(140,400));d=ImageDraw.Draw(canvas)
    d.rectangle((140,400,940,1200),outline=(63,81,103),width=3)
    if 'palmpilot' in subject.casefold() and subject_reference is None:
        draw_pda(d)
    d.text((76,354),FORMAT['copy']['eyebrow'],font=ImageFont.truetype(FONT,26),fill=blue)
    d.text((72,1395),'Before smartphones…' if 'palmpilot' in subject.casefold() else 'Remember this?',font=ImageFont.truetype(BOLD,37),fill=amber)
    details,detail_px,line_spacing=detail_layout(subject,angle)
    for i,line in enumerate(details):
        d.text((72,1460+i*line_spacing),line,font=ImageFont.truetype(BOLD,detail_px),fill=white)
    d.rounded_rectangle(CAPTION_BOX,radius=16,fill=(25,31,44))
    d.text((70,1850),FORMAT['copy']['cta'],font=ImageFont.truetype(FONT,32),fill=blue)
    canvas.save(output)
    return output,subject_visual,subject_reference_sha256


def caption_cues(script,duration):
    """Time caption cues that break on sentence/clause boundaries.

    A hard N-word split cuts mid-sentence ("Meet Zip Drive. A chunky") which
    reads as truncated. Instead: accumulate words up to max_words_per_cue and
    break after the last punctuation mark within that window, so each cue ends
    on a clause/sentence boundary and the caption reads as complete phrases.
    """
    import re
    words=script.split()
    if not words or duration <= 0:
        raise ValueError('Complete narration is required for burned captions')
    limit=FORMAT['captions']['max_words_per_cue']
    # 2026-12-06 correlation fix: a cue may not end inside a noun phrase, so a
    # window that only "fits" by cutting mid-phrase is pushed to the next
    # punctuation mark. A full stop is the preferred boundary; otherwise the
    # break moves back to the nearest clause mark (comma/semicolon/colon) so
    # the caption reads as a complete thought instead of "…with a focused".
    CLAUSE_RE = re.compile(r'[,;:]')
    SENTENCE_CAP = 2 * limit
    # 2026-12-06 correlation fix: a single sentence may exceed the word budget
    # (some catalog facts are one long sentence). When it does, split the
    # sentence at its nearest clause mark so no caption is left unrenderable.
    def _clause_split(text: str, max_words: int) -> list[str]:
        """Split one sentence into <=max_words chunks at clause marks."""
        if max_words < 1:
            return [text]
        # 2026-12-06 correlation fix: never end a chunk on a dangling
        # determiner/pronoun ("...than a" | "floppy..."). If the word at the
        # split point is one of these, try shifting the split one word later
        # when the longer chunk still renders within the caption band.
        DANGLING = {'a','an','the','this','that','these','those','its','their',
                    'my','your','his','her','our','some','any','all','more','most',
                    'less','least','than','as','another','such','each','every'}
        chunks = [text]
        out = []
        # A single in-flight chunk: the stack can only grow if a piece is
        # re-added unchanged, so guard against that explicitly.
        guard = 0
        while chunks and guard < 200:
            guard += 1
            chunk = chunks.pop(0)
            if len(chunk.split()) <= max_words:
                out.append(chunk)
                continue
            # nearest clause mark inside the chunk, at or past max_words
            best = -1
            for m in CLAUSE_RE.finditer(chunk):
                if len(chunk[:m.end()].split()) >= max_words:
                    best = m.end()
            if best > 0 and chunk[:best].strip():
                chunks.insert(0, chunk[best:].strip())
                chunks.insert(0, chunk[:best].strip())
                continue
            # No clause mark: split at a whole-word boundary inside the budget.
            # Avoid leaving a dangling determiner at the end of the first chunk.
            pieces = chunk.split()
            cut = max_words
            if cut < len(pieces) and pieces[cut - 1].lower().strip('.,?!;:"\'') in DANGLING:
                # Try one word further if it still renders and the rest is non-empty
                alt_cut = cut + 1
                if alt_cut < len(pieces):
                    alt_left = ' '.join(pieces[:alt_cut])
                    alt_right = ' '.join(pieces[alt_cut:])
                    try:
                        from retrobyte_video_format import caption_layout as _cl
                        _cl(alt_left)
                        _cl(alt_right)
                        cut = alt_cut
                    except Exception:
                        pass
            out.append(' '.join(pieces[:cut]))
            rest = ' '.join(pieces[cut:])
            if rest:
                chunks.insert(0, rest)
        return [c for c in out if c]

    groups=[];current=[];last_break=-1;last_clause=-1
    for i,word in enumerate(words):
        current.append(word)
        if re.search(r'[.!?]$',word):
            last_break=len(current); last_clause=-1
        elif CLAUSE_RE.search(word):
            last_clause=len(current)
        at_cap = len(current) >= SENTENCE_CAP
        if last_break>0 and (len(current)>=limit or at_cap):
            boundary = last_break
        elif last_clause>0 and (at_cap or len(current)>=limit):
            boundary = last_clause
        else:
            boundary = 0
        if boundary:
            groups.append(' '.join(current[:boundary]))
            current = current[boundary:]
            last_break = -1
            last_clause = -1
    if current:
        groups.append(' '.join(current))
    # Any group still too long for the caption band is split at a clause mark,
    # then — if still too long — at the word boundary nearest the middle, so
    # no caption is ever left unrenderable or cut mid-word.
    # Note: the band allows up to 3 lines, but captions are read as quick
    # bursts, so anything needing 3 lines is split into 2 cues instead.
    MAX_LINES = 2
    final = []
    for group in groups:
        try:
            from retrobyte_video_format import caption_layout as _cl
            body, px = _cl(group)
            if body.count("\n") + 1 <= MAX_LINES:
                final.append(group)
                continue
        except Exception:
            body, px = "", 0
        split = _clause_split(group, limit)
        if len(split) > 1:
            final.extend(split)
            continue
        # No clause mark: fall back to an even whole-word split (word-safe).
        pieces = _clause_split(group, limit)
        final.extend(pieces) if len(pieces) > 1 else final.append(group)
    groups = final
    # The layout guard must also account for a long single sentence that never
    # got a split opportunity (no clause marks, few words): force a word-safe
    # split if the band still cannot render it.
    stable = []
    for group in groups:
        try:
            from retrobyte_video_format import caption_layout as _cl
            _cl(group)
            body, px = _cl(group)
            if body.count("\n") + 1 <= MAX_LINES:
                stable.append(group)
                continue
        except Exception:
            body, px = "", 0
        # Too many lines (or unrenderable): split at the word boundary nearest
        # the middle. Both halves must fit on their own.
        words = group.split()
        half = len(words) // 2
        split_at = None
        for cut in range(half, len(words)):
            try:
                _cl(" ".join(words[:cut]))
                _cl(" ".join(words[cut:]))
                split_at = cut
                break
            except Exception:
                continue
        if split_at:
            stable.append(" ".join(words[:split_at]))
            stable.append(" ".join(words[split_at:]))
        else:
            # Last resort: hard word split so a cue is never left unrenderable.
            stable.append(" ".join(words[:limit]))
            stable.append(" ".join(words[limit:]))
    groups = stable
    cues=[];offset=0
    for group in groups:
        count=len(group.split());end=offset+count
        cues.append({'start':round(duration*offset/len(words),3),'end':round(duration*end/len(words),3),'text':group})
        offset=end
    return cues


def render(scene,audio,avatar,subject,angle,narration,output,subject_reference=None):
    output=Path(output);frame=output.with_suffix('.png')
    _frame,subject_visual,subject_reference_sha256=compose_frame(
        scene,subject,angle,frame,subject_reference=subject_reference)
    meta=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','json',str(audio)]))
    duration=float(meta['format']['duration'])
    cues=caption_cues(narration,duration)
    filters=[]
    for i,cue in enumerate(cues):
        body, font_px = caption_layout(cue['text'])
        text=output.with_name(output.stem+f'-cue-{i}.txt');text.write_text(body,encoding='utf-8')
        cue['font_px'] = font_px
        filters.append(f"drawtext=fontfile={BOLD}:textfile='{text}':expansion=none:fontsize={font_px}:fontcolor=white:x=(w-text_w)/2:y={FORMAT['captions']['y']}:enable='gte(t,{cue['start']})*lt(t,{cue['end']})'")
    filter_path=output.with_suffix('.filter');filter_path.write_text('[0:v]'+','.join(filters)+'[out]')
    base=output.with_name(output.stem+'-captioned.mp4')
    result=subprocess.run(['ffmpeg','-y','-v','error','-filter_complex_threads','1','-loop','1','-framerate','30','-i',str(frame),'-i',str(audio),'-filter_complex_script',str(filter_path),'-map','[out]','-map','1:a','-c:v','libx264','-preset','veryfast','-crf','20','-threads','2','-pix_fmt','yuv420p','-c:a','aac','-t',str(duration),'-movflags','+faststart',str(base)],capture_output=True,text=True,timeout=300)
    if result.returncode:
        raise RuntimeError(result.stderr[-1600:])
    overlay_avatar(base,Path(avatar),output,AVATAR_BOX)
    return {'path':str(output),'duration':duration,'scene_sha256':__import__('hashlib').sha256(Path(scene).read_bytes()).hexdigest(),'format_id':FORMAT['id'],'profile_sha256':PROFILE_SHA256,'scene_mode':FORMAT['scene']['mode'],'subject_visual':subject_visual,'subject_reference_path':str(subject_reference) if subject_reference is not None else None,'subject_reference_sha256':subject_reference_sha256,'avatar_box':AVATAR_BOX,'caption_box':CAPTION_BOX,'caption_cues':cues}
