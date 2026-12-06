"""Verify fixed background, avatar motion, caption pixels, and full narration."""
import sys
import tempfile
import subprocess
import json
import unittest
from pathlib import Path
from PIL import Image, ImageChops, ImageStat, ImageFont
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from retrobyte_still_video import render, caption_cues, caption_layout, CAPTION_BOX, BOLD
import retrobyte_discovery_video as generator
from retrobyte_video_format import FORMAT, file_hash, validate_render

class StillVideoTests(unittest.TestCase):
    def test_script_is_grounded(self):
        script=generator.narrate('The PalmPilot','A pocket organizer for notes.',0)
        self.assertIn('PalmPilot',script);self.assertIn('appointments and notes',script)
        self.assertNotIn('kitchen',script.casefold())
        cues=caption_cues(script,10)
        self.assertEqual(cues[0]['start'],0);self.assertEqual(cues[-1]['end'],10)
        self.assertEqual(' '.join(c['text'] for c in cues),script)

    def test_cues_never_split_a_noun_phrase(self):
        # Regression: the window-filling loop used to break as soon as the
        # buffer was full, so a 9-word body could be cut mid-phrase
        # ("...with a focused" | "light beam.") leaving a dangling cue.
        script = ("Meet Laser Printer. A desk machine fused toner onto paper "
                  "with a focused light beam. RetroByte wants to know: would you use one today?")
        cues = caption_cues(script, 10)
        self.assertEqual(' '.join(c['text'] for c in cues), script)
        for cue in cues:
            # No cue may END on an unfinished modifier. The phrase may be
            # present, but only when its noun ("beam") lands in the same cue.
            self.assertTrue(not cue['text'].rstrip('.?!').endswith('with a focused'),
                            cue['text'])

    def test_cues_split_when_one_sentence_exceeds_the_word_budget(self):
        # Regression: a single long sentence (no clause marks) used to render as
        # one unrenderable caption or loop forever in the clauser splitter.
        script = ("A small cartridge protected a rewritable digital music disc "
                  "you could record again and again.")
        cues = caption_cues(script, 12)
        self.assertEqual(' '.join(c['text'] for c in cues), script)
        self.assertGreaterEqual(len(cues), 2)
        for cue in cues:
            body, font = caption_layout(cue['text'])
            self.assertLessEqual(len(body.splitlines()), 2)

    def test_cues_terminate_on_a_whole_word(self):
        # Regression: the no-clause fallback sliced by character count and
        # produced cues like "Electrical | ly control | led pins i".
        script = ("A phone-line printer scanned a page and sent it across the world "
                  "as a slow, squealing copy.")
        cues = caption_cues(script, 12)
        for cue in cues:
            self.assertTrue(cue['text'].split(), cue)
            # The re-joined text must equal the narration word for word.
        self.assertEqual(' '.join(c['text'] for c in cues), script)
        for cue in cues:
            self.assertNotIn('  ', cue['text'])  # no broken/empty fragments

    def test_cues_do_not_end_on_a_dangling_determiner(self):
        # Regression: the no-clause fallback split at exactly max_words, which
        # could leave "...than a" | "floppy..." - a caption ending on a
        # determiner with its noun in the next cue. The splitter now shifts
        # one word later when the extra word still renders.
        script = ("Meet Zip Drive. A chunky removable cartridge held far more "
                  "files than a floppy and clicked satisfyingly into its drive. "
                  "RetroByte wants to know: would you use one today?")
        cues = caption_cues(script, 11.35)
        self.assertEqual(' '.join(c['text'] for c in cues), script)
        DANGLING = {'a','an','the','this','that','these','those','its','their',
                    'my','your','his','her','our','some','any','all','more','most',
                    'less','least','than','as','another','such','each','every'}
        for cue in cues:
            last = cue['text'].split()[-1].lower().strip('.,?!;:"\'')
            self.assertNotIn(last, DANGLING, cue['text'])

    def test_real_renderer(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp);scene=tmp/'scene.png';audio=tmp/'voice.wav';output=tmp/'out.mp4'
            Image.new('RGB',(640,640),(40,66,82)).save(scene)
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=440:duration=3.2',str(audio)],capture_output=True,check=True)
            avatar=Path('/home/pcmedicalist/pcmedicalist/pcmedicalist-retrobyte/images/brand/retrobyte-video-avatar.mp4')
            result=render(scene,audio,avatar,'The PalmPilot','Pocket notes','Your calendar had a stylus. Would you use one today?',output)
            result.update({'voice':'kokoro-onnx:am_fenrir','avatar_source':str(avatar),
                           'avatar_sha256':file_hash(avatar),
                           'narration':'Your calendar had a stylus. Would you use one today?'})
            self.assertTrue(validate_render(output,result)['passed'])
            import textwrap
            for cue in result['caption_cues']:
                font=ImageFont.truetype(BOLD,cue['font_px'])
                self.assertLessEqual(max(font.getlength(line) for line in textwrap.wrap(cue['text'],38)),900)
            meta=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration:stream=codec_type,width,height','-of','json',str(output)]))
            self.assertAlmostEqual(float(meta['format']['duration']),3.2,delta=.12)
            self.assertEqual(len([s for s in meta['streams'] if s['codec_type']=='video']),1)
            self.assertEqual((meta['streams'][0]['width'],meta['streams'][0]['height']),(1080,1920))
            frames=[]
            for sec in (.4,2.4):
                path=tmp/f'{sec}.png';subprocess.run(['ffmpeg','-v','error','-ss',str(sec),'-i',str(output),'-frames:v','1',str(path)],capture_output=True,check=True);frames.append(Image.open(path).convert('RGB'))
            # Device scene has no pan, zoom or animation outside the avatar.
            diff=ImageChops.difference(frames[0].crop((100,450,590,1000)),frames[1].crop((100,450,590,1000)))
            self.assertLess(sum(ImageStat.Stat(diff).mean),3)
            # Avatar changes across time, while the background stays fixed.
            diff=ImageChops.difference(frames[0].crop((620,1100,1010,1600)),frames[1].crop((620,1100,1010,1600)))
            self.assertGreater(sum(ImageStat.Stat(diff).mean),1)
            region=frames[0].crop((70,1680,1010,1805))
            pixels=list(region.get_flattened_data() if hasattr(region,'get_flattened_data') else region.getdata())
            self.assertGreater(sum(1 for r,g,b in pixels if min(r,g,b)>200),500)

if __name__=='__main__':unittest.main()
