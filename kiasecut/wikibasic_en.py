"""Basics: the English wiki's new pages of the second level - the same pages, with the same parts, as wikibasic.py."""

GUIDES_BASIC = {
    "guide:text_style": ("Text styles", """<h1>Text styles</h1>
<p>An outline, a shadow or a box behind the letters keeps text readable on any picture. Once you have a look you like, you can save it and use it every time.</p>
<h3>Outline, shadow, box</h3>
<p>Select a text clip and pick the <b>Look</b> tab at the top of the Properties panel:</p>
<ul>
<li><b>Fill and outline</b>: the colour of the letters is Color, under Font on the <b>Parameter</b> tab, and it can have transparency (A): half see-through letters let what is behind them show; choose Gradient beside it and the letters go from one colour to another across the text box: click the gradient bar to add a colour, drag to move it, then pick linear, radial, angular or diamond and set the angle. Outline is under Color: tick Enabled to draw a line around the letters' edges, its colour (with transparency) again plain or a gradient. On the Look tab, untick Fill to keep only the outline; there too are the outline's width, whether it sits inside or outside the letters, its corners (round, sharp, cut), a soft edge (the edge fades out) and dashed styles. White letters with a black outline show on light and dark pictures alike.</li>
<li><b>More outlines</b>: press "+ Add outline" for another outline; each has its own colour, width, place, corners, soft edge and line style, and can sit behind the fill. The higher in the list, the further in front; move them with ↑ ↓ and delete with ×. For example a thick white outline with a black one around it.</li>
<li><b>Shadow</b>: tick Enabled for a shadow behind the letters; set its colour (with transparency), which way it falls and how blurred it is. Area is <b>Words only</b> or <b>Whole clip (with its background)</b>: with the second the box casts the shadow too, and its direction does not turn with the text. Changing it keeps the look as close as it can.</li>
<li><b>Background</b>: tick Enabled for a box behind the text (like a caption bar); the padding is the room between the letters and the edge of the box, the radius rounds its corners.</li>
</ul>
<p align="center"><img src="shot:basic_text_look"></p>
<p>Every setting has its ◆ for keyframes, so the outline can fade in, for example (see [[guide:keyframes|Your first animation: keyframes]]).</p>
<h3>Ready-made styles</h3>
<ol>
<li>Open the Basic objects panel and pick Text.</li>
<li>It holds White, Black outline, Black box, Shadow…, and moving ones too (Fade up by letter, Typewriter and so on).</li>
<li>Drag a style onto the timeline: it becomes a new text clip with that look; just change the words.</li>
</ol>
<h3>Saving your own style</h3>
<ol>
<li>Select the text clip you set up on the timeline.</li>
<li>At the top of the Basic objects panel switch to My Library and pick Text style.</li>
<li>Press Save current text and give it a name. The font, colours, outline, shadow and box are all kept.</li>
</ol>
<p>Then right-click the style: Apply to the selected text gives the selected text clips this look; Add text with this style adds a new one at the playhead. Styles live in the Library, so every project can use them.</p>
<h3>Try it yourself</h3>
<ol>
<li>Make a title in white letters with a 4 px black outline and a soft shadow.</li>
<li>Save it as My title.</li>
<li>Add another text clip and give it the same look with Apply to the selected text.</li>
</ol>
<p>More typesetting (letter and line spacing, text boxes) comes in Intermediate, in [[guide:text_layout|Typesetting text]].</p>"""),

    "guide:transitions": ("Transitions", """<h1>Transitions</h1>
<p>A <b>transition</b> is how one clip turns into the next: a slow cross-fade, a push, a flash. KiaseCut has a set of built-in transitions to drop on the junction of two clips; you can also make your own, or open a built-in one and change it.</p>
<h3>Putting a transition in</h3>
<ol>
<li>Open the Transition panel (next to the Library) and pick one under Built-in, Cross dissolve for example.</li>
<li>Drag it onto the junction of two clips that <b>meet</b> on the same track. A transition block appears on the junction.</li>
<li>Drag the block's edges to change its length; click the block to change its length, alignment, sound cross-fade and the transition's own parameters (the colour of a dip, say) in the Properties panel.</li>
<li>Right-click the block: the overlap in the middle of the junction, before it or after it; Delete takes the transition off and leaves the clips.</li>
</ol>
<p>The clips themselves are not moved or lengthened: the overlap uses the <b>spare material</b> past their ends. Where there is none, the first / last frame is held, and the block is hatched to say so.</p>
<h3>Laying one clip over another</h3>
<p>While dragging a clip, <b>hold Shift</b> and lay it over the tail of the clip before it (or the head of the clip after it) on the same track: a crossed box shows the overlap, and letting go makes it a cross-fade. The part of the moved clip that lies on the other is not lost, it becomes spare material; both clips go on playing through the overlap as they were, keyframes and effects too. Without Shift, dragging works as before.</p>
<h3>Built-in transitions</h3>
<ul>
<li><b>Cross dissolve, Dip to black, Dip to white, Flash</b>: a fade, through a colour, a quick flash (the flash stays as short however long the transition is).</li>
<li><b>Push, Slide, Wipe</b>: each in four directions, ← → ↑ ↓.</li>
<li><b>Zoom, Spin, Blur, Glitch, Pieces</b>.</li>
</ul>
<p>Right-click a built-in one ▸ Open to change (this project's copy): you change this project's copy, never another project's.</p>
<h3>Making your own</h3>
<ol>
<li>Transition panel ▸ This project ▸ <b>+ New transition</b>. It opens in a tab of its own.</li>
<li>It holds two layers: <b>A</b> (the clip before) below and <b>B</b> (the clip after) above. They are ordinary layers: move, scale, turn, keyframe them, add effects and masks, put texts, shapes and light over or under them. Where the transition is used, A and B become the two real clips. Deleted one by mistake? Right-click an empty spot of the timeline ▸ Bring back A (or B).</li>
<li>The ruler runs 0 % - 100 %: on a junction of 0.5 s or 3 s the animation stretches alike. To keep a part (a flash, say) the same length always, mark it with {{key:play.mark_in|I}} and {{key:play.mark_out|O}}, right-click the ruler ▸ Make the In / Out range a fixed length (as long as it is in a 1 second transition, it always is).</li>
<li>Right-click A or B ▸ Picture to preview with…: a picture or a video to see it better while you work; where it is used, the real clip shows.</li>
<li>Back on the timeline, drag it from This project onto a junction. To use it in other projects too: right-click it under This project ▸ Save to Library; every project can then drag it from My Library.</li>
</ol>
<p>More ways: the node editor's Add menu has <b>Transition ▸ A / B</b>, the two clips as node inputs (B's brightness as a mask, a displacement wipe…). The Pieces effect cuts the picture into strips, a grid or broken glass that fly off one after another: put it on A and keyframe Progress from 0 to 100 for a shattering transition. To decide the cut yourself, draw some shapes, select A and add the shapes, right-click ▸ Cut into pieces by shapes: each shape cuts out a piece of A to keyframe on its own. To let whoever uses it change a colour or a direction, make the value a parameter as in a [[guide:compound|component]], then change it in the Properties panel.</p>
<h3>By hand with keyframes</h3>
<p>You can do without one: put the second clip on the track above, overlapping the first a little, set its Opacity % to 0 at its start and press ◆, then 1 second on ({{key:play.forward_second|Shift+→}}) set it to 100: a cross-fade. Position X from 2 (outside the picture) to 0 pushes it in from the right; Scale from 0 to 1 zooms it in.</p>
<p>Transitions in drafts imported from CapCut are not imported; put them in again in KiaseCut.</p>
<h3>Try it yourself</h3>
<ol>
<li>Put a 1 second cross dissolve between two pictures, then make it 2 seconds.</li>
<li>Hold Shift and drag a third picture onto the tail of the second.</li>
<li>Make a new transition in which B spins in from small.</li>
</ol>"""),

    "guide:speed": ("Speed", """<h1>Speed</h1>
<p>Fast forward, slow motion, holding one frame: select a video (or sound, or compound) clip and pick the <b>Time</b> tab at the top of the Properties panel.</p>
<h3>Faster, slower</h3>
<ul>
<li><b>Rate</b>: 2 × is twice as fast, and the clip becomes half as long; 0.5 × is half as fast, and the clip twice as long. Drag it or type a number (from 0.01 × to 100 ×).</li>
<li><b>Length</b>: type the seconds you want and the rate follows, to fit a 12 second video into an 8 second gap, for example.</li>
<li><b>Keep pitch</b>: when ticked, the sound does not go higher or lower with the speed (unlike a tape). Untick it and fast sound gets squeaky, slow sound deep. It works with a speed curve too; where the clip plays backwards or stands still the pitch follows the speed.</li>
</ul>
<p align="center"><img src="shot:basic_speed"></p>
<p>The same footage is always played, only faster or slower, so changing the rate changes the length of the clip; the clips after it do not move by themselves.</p>
<h3>Speed curve</h3>
<p>Tick <b>Speed curve</b> and a curve appears below it: the left is the start of the clip, the right its end; higher is faster.</p>
<ul>
<li>Double-click to add a point and drag points to change the speed; right-click a point to remove it.</li>
<li>Low in the middle and high at the sides, for example: fast at both ends, slow motion in between.</li>
<li>While you drag, the new length of the clip is shown below; it only changes when you let go.</li>
<li>Right-click the clip on the timeline and choose Show speed curve on the timeline: its volume line is replaced by the speed line, with the same dragging, double-click to add and right-click to remove.</li>
<li>Splitting or trimming the clip leaves every picture where it was in time: each piece plays its own part of the curve, and pulling the edge back out brings the rest of the curve back. Changing the curve of a cut clip changes the part it plays.</li>
</ul>
<h3>In-between frames: slow motion between two frames</h3>
<p>When a video plays slower than it was recorded, something has to fill the time between two real frames. <b>In-between frames</b> in the properties picks how:</p>
<ul>
<li><b>Nearest frame</b>: the closest frame stays, so very slow footage steps frame by frame.</li>
<li><b>Mix</b>: the two frames cross-fade: smoother, but fast movement leaves a ghost.</li>
<li><b>Optical flow</b>: the motion is worked out and both frames are moved to the place in between: the smoothest, and each frame takes longer (what was worked out is remembered). Computers without OpenCV (Android, for example) mix instead.</li>
</ul>
<h3>Interlaced videos</h3>
<p>Television recordings, DVDs and old camcorders are often interlaced; KiaseCut deinterlaces them by itself, so there are no comb lines. Some files are only marked as interlaced while their pictures are whole (25p from some cameras, films shown on television), and deinterlacing makes those a little softer: tick <b>Don't deinterlace</b> in the inspector and the clip shows the file as it is. Only videos marked as interlaced, or with some interlaced pictures in them, have this option; a recording that turns interlaced on the way is looked through in the background first, and the option appears after that. An exported MLT / Kdenlive project file does not carry it: other programs still deinterlace the clip.</p>
<h3>Freeze frame: holding one frame</h3>
<p>Tick <b>Freeze frame</b> and the whole clip stays on one frame, like a picture (with no sound). The frame box beside it picks which frame, or put the playhead on the picture you want and press Playhead.</p>
<p>To stop a video halfway: split it with {{key:edit.split|Ctrl+B}} where it should stop and freeze the second half.</p>
<h3>Reverse</h3>
<p>Turn on the speed curve and tick <b>Reverse</b> under it: the middle of the curve becomes 0 (the picture holds) and below it the speed is negative, so the clip plays backwards (the sound too). The whole line at -1x plays the whole clip backwards; it can also go forwards, back, and forwards again.</p>
<h3>Preview playback speed is something else</h3>
<p>{{key:play.slower|J}} / {{key:play.pause|K}} / {{key:play.faster|L}}: {{key:play.slower|J}} slows the preview down, {{key:play.pause|K}} pauses, {{key:play.faster|L}} speeds it up (0.25 × to 4 ×); the preview's Playback settings have them too. This only helps you watch faster or more closely; it <b>does not change</b> the clips or the export.</p>
<h3>Try it yourself</h3>
<ol>
<li>Set a video to 2 × and listen with and without Keep pitch.</li>
<li>Make a video exactly 5 seconds long with Length.</li>
<li>Make a speed curve that is slow in the middle.</li>
<li>Hold the last frame of a video for 2 seconds (split + freeze frame).</li>
</ol>"""),

    "guide:subtitles": ("Subtitles", """<h1>Subtitles</h1>
<p>In KiaseCut, subtitles are <b>a row of text clips on one track</b>, one per line. The Subtitles panel changes the words of all of them at once.</p>
<h3>Making subtitles</h3>
<ol>
<li>Keep one track for subtitles. Make the first line with {{key:edit.text|Ctrl+T}} and set its font, size and place (usually low in the picture); the Black box [[guide:text_style|text style]] works well.</li>
<li>Stretch it to as long as that line is spoken.</li>
<li>Select it, press {{key:edit.duplicate|Shift+D}} to duplicate it, drag the copy to the next line's time and stretch it to fit. Do every line like this; leave the words for later.</li>
</ol>
<p>This way every line looks the same.</p>
<h3>Changing all the words at once</h3>
<ol>
<li>Select every text clip on the subtitle track: right-click the track's name ▸ Select all clips on the track (or Ctrl / Shift + click, or drag a box).</li>
<li>Open the Subtitles panel: each clip's words are one line, in time order.</li>
<li>Type your changes. A line break inside one clip is written <code>\\n</code>.</li>
<li>Press Apply (Ctrl+Enter). It only works when there are exactly as many lines as clips; Revert drops your changes.</li>
</ol>
<p>This is the fastest way to paste in a script: time the clips first, then paste every line at once.</p>
<h3>Auto subtitles and the subtitle list</h3>
<p>Edit ▸ Auto subtitles… listens to the selected sound clips, makes each line a text clip and remembers <b>when every character is said</b>. Then the Subtitle list panel opens (the Window menu opens it too), with every line of one track:</p>
<ul>
<li>Click a line: the playhead goes to it and its clip is selected on the timeline. Double-click it (or just type) to change its words.</li>
<li><b>Enter</b> while typing cuts the line in two at the cursor, at the time that character is said.</li>
<li><b>Backspace</b> at the start of a line joins it to the line before; <b>Delete</b> at its end brings the next line in. ↑ / ↓ go on typing in the line before / after.</li>
<li>Right-click: split into words, split into characters (a clip each, for animated text), join, delete.</li>
<li>The strip under the list shows the line's characters: drag a character's edge to move its time, click one to go there, double-click one to cut before it.</li>
<li>Split lines again… cuts the whole track (or the selected lines) again by how many characters a line may have and how long a pause starts a new one, without listening again.</li>
<li>Sync look: set <b>one</b> line up the way you want it in the properties (font, size, colours, outline, shadow, background, bold, position), select that line, then press Sync look to give the whole track (or only the selected lines) the same look. The words and times stay. Right-clicking a line has the same choice.</li>
<li>Find / Replace with: next, replace in this line, replace all. Changed words keep the times of the characters around them.</li>
<li>Import… reads .srt / .vtt subtitles onto a new track; Export writes .srt or .vtt.</li>
</ul>
<p>A model is downloaded the first time it is used. While it downloads, <b>Download in background</b> closes the window so you can go on working, and recognition starts by itself once it is done; the progress, cancelling and deleting downloaded models are in [[set:downloads|Settings ▸ Downloads]], and the status bar says when it is done. You can open another timeline meanwhile: the subtitles go into the one you asked for them in. One can go on in the background at a time; choose Auto subtitles… again to stop it. Closing the project stops it.</p>
<h3>Good to know</h3>
<ul>
<li>The Subtitles panel only changes <b>text clips</b> on <b>one track</b>; when other clips or other tracks are selected, it says so.</li>
<li>Subtitles in drafts imported from CapCut become ordinary text clips, which the Subtitles panel and the subtitle list edit just the same (a line without character times spreads them evenly over itself).</li>
</ul>
<h3>Try it yourself</h3>
<ol>
<li>Make one subtitle and {{key:edit.duplicate|Shift+D}} two more.</li>
<li>In the Subtitles panel change all three to your own lines and press Ctrl+Enter.</li>
</ol>"""),

    "guide:smooth": ("A choppy preview: proxies and preview quality", """<h1>A choppy preview: proxies and preview quality</h1>
<p>With big footage (4K, very long videos) or many effects, the preview may stutter. These settings only make the <b>preview</b> smoother; <b>the export looks the same</b>.</p>
<h3>Preview quality</h3>
<p>The 1× menu under the preview:</p>
<ul>
<li><b>1×</b>: drawn at the project's full resolution, the sharpest and the hardest work.</li>
<li><b>1/2×, 1/4×</b>: drawn at half or a quarter of the size, much faster. While editing you rarely see a difference.</li>
<li><b>Auto</b>: follows the size of the preview: a small preview is drawn smaller.</li>
</ul>
<h3>Proxies</h3>
<p>Some videos (long ones from phones and cameras above all) only hold a whole picture every few seconds, so moving the playhead means working forward from the last one, which is slow. A <b>proxy</b> is a small temporary copy KiaseCut makes of such a video in the background; the preview reads it when you jump around, and it is smooth again.</p>
<ul>
<li>Nothing to do by hand: videos of 720 lines or more with a whole picture less than once a second get one in the background after import; until it is ready, the original is used.</li>
<li>Proxies are at most 540 lines high, so they are only used at preview quality 1/2× or 1/4×; at 1× the original is read.</li>
<li>The export always uses the originals.</li>
<li>The switch is [[set:system/preview_proxy|Preview proxies for long videos in File ▸ Settings… ▸ System]]; {{setting:preview_proxy|it is on by default}}.</li>
</ul>
<h3>RAM preview cache</h3>
<p>Drawn frames stay in memory, so they show at once when played again or scrubbed to. The <b>green line</b> under the timeline's ruler shows what is ready. While nothing plays, KiaseCut draws the frames after the playhead (or the chosen range) ahead of time. How much memory it may use is set in [[set:system/ram_share|Settings… ▸ System]].</p>
<p>Frames that are slow to draw are kept on disk too (in the project's cache), so they need not be drawn again the next time the project is opened. They are compressed while playing; once it stops, the exact frame takes their place.</p>
<h3>A big cache</h3>
<p>Waveforms, proxies and drawn pictures are kept in the project's cache. When it takes too much room, File ▸ Clear project cache… removes them; your media and the project are untouched, and they are made again when needed.</p>
<h3>Still choppy</h3>
<p>Look at In use under [[set:system/gpu_used|Settings… ▸ System]]: a name like llvmpipe means the CPU is drawing; see the graphics card part of [[guide:settings|Settings]].</p>
<h3>Try it yourself</h3>
<ol>
<li>Set the preview quality to 1/2× and play the same part again: is it smoother?</li>
<li>Play a part with effects twice and watch the green line under the ruler.</li>
</ol>"""),

    "guide:sound_basic": ("Sound: detach, normalize, noise reduction", """<h1>Sound: detach, normalize, noise reduction</h1>
<p>The three things you do with sound most often: take a video's sound out, make every clip equally loud, and remove a hiss in the background. All of it works on the Edit page.</p>
<h3>Detach audio</h3>
<p>A video clip's sound goes with its picture. To edit the sound on its own (cut the picture but keep the sound, or let the sound start a little before the picture), take it apart:</p>
<ol>
<li>Right-click the video clip ▸ <b>Detach audio</b>.</li>
<li>The sound becomes a clip on an audio track below, at the same place and length; the video clip goes silent. Its volume and the volume's keyframes go with the sound.</li>
</ol>
<p>Recordings with several sound tracks (two microphones, say) show Detach all audio tracks instead, and each becomes a clip of its own.</p>
<h3>Normalize</h3>
<p>Sound recorded at different times is not equally loud. <b>Normalize</b> brings the part of the sound a clip uses to one target by itself:</p>
<ol>
<li>Select a sound clip (or a video clip with sound) and tick Normalize in the Properties panel's Sound tab.</li>
<li>Pick how: <b>Peak</b> brings the loudest point to a number of dB; <b>Loudness (LUFS)</b> makes the whole clip <b>sound</b> equally loud, which suits speech better.</li>
<li>The ▾ holds common targets: YouTube / Spotify −14 LUFS, Podcast −16, broadcast −23.</li>
</ol>
<p>The volume still works as before, on top of the normalizing. To make all the speech in a video equally loud, give every spoken clip the same LUFS target.</p>
<h3>Noise reduction</h3>
<p>A steady noise under a recording (hiss, air conditioning, hum) can be pushed down with the <b>Noise reduction</b> effect:</p>
<ol>
<li>Select the noisy clip: the Effects panel shows the effects of its sound.</li>
<li>Drag Noise reduction from the Sound effect presets panel onto the clip (or press + Add effect in the Effects panel ▸ Voice ▸ Noise reduction).</li>
<li>Play and listen, then set Reduction (how far down), Sensitivity (higher removes more; too high and voices get thin) and Smooth.</li>
</ol>
<p>Noise reduction finds the noise itself, with no sample needed: for each pitch it takes the quietest sound of the last 1.5 seconds or so as the noise, so it is still learning in the first second or two, and a sound that stays exactly the same for a long time (a held note, a hum) is taken for noise too.</p>
<p>The other sound effects (EQ, compressor, reverb…) and the whole mixer are in Intermediate's [[guide:sound|The Sound page and the mixer]].</p>
<h3>Try it yourself</h3>
<ol>
<li>Detach a video's sound, then shorten the video and keep the sound.</li>
<li>Normalize two recordings of different loudness to −16 LUFS and listen: are they equally loud now?</li>
<li>Put noise reduction on a recording with a hiss and compare it on and off (the switch beside the effect).</li>
</ol>"""),
}
