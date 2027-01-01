"""Intermediate: the English wiki's new pages of the third level - the same pages, with the same parts, as wikimid.py."""

GUIDES_MID = {
    "guide:masks": ("Masks", """<h1>Masks</h1>
<p>A <b>mask</b> decides which parts of a clip show: inside the mask stays, outside turns see-through and shows the tracks below. Use it for a round picture-in-picture, to change the colour of only part of the picture, or to let text come out from behind a line.</p>
<h3>Adding a mask</h3>
<ol>
<li>Select the clip, open the Mask panel and tick Enable mask.</li>
<li>Pick a Shape: Linear, Mirror band, Circle, Rectangle, Path; or use the picture of something else: Compound, Picture, Video, Track.</li>
<li>Set Center, Size and Rotation °, or press Edit mask ({{key:edit.mask_edit|Shift+M}}) and drag it right in the preview.</li>
</ol>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Shape</th><th>What stays</th></tr>
<tr><td>Linear</td><td>One side of a line (rotate it to change the direction)</td></tr>
<tr><td>Mirror band</td><td>A band between two parallel lines</td></tr>
<tr><td>Circle, Rectangle</td><td>The inside of the circle or the box</td></tr>
<tr><td>Path</td><td>A shape you draw with the pen: press Edit path, or press {{key:preview.pen|P}} over the preview (see [[guide:pen|The pen and paths]])</td></tr>
<tr><td>Compound, Picture, Video</td><td>As that picture is: Type picks Alpha (where it is opaque stays) or Brightness (the brighter, the more stays); Edit range picks which part of the video or compound is used</td></tr>
<tr><td>Track</td><td>The picture of another track of the same level at the same moment</td></tr>
</table>
<p align="center"><img src="shot:mid_masks"></p>
<h3>Editing in the preview</h3>
<p>While Edit mask is on, dragging in the preview moves the mask, not the clip: drag the middle to move it, the squares to resize, the dot to turn and the arrow to feather. Press it again, select another clip or close the Mask panel to go back to normal.</p>
<ul>
<li><b>Feather</b>: softens the edge; higher is softer.</li>
<li><b>Invert</b>: swaps what stays and what goes (to cut a hole, for example).</li>
<li>Unticking Enable mask only stops the cutting for now and keeps the settings; Remove deletes them.</li>
<li>Every mask value has its ◆, so the mask can move and grow with keyframes; "Enable mask" has one too, so the mask can start or stop cutting at a certain time.</li>
</ul>
<h3>Other places masks are used</h3>
<ul>
<li><b>An effect's mask</b>: each effect in the Effects panel can have a mask of its own, and then works only inside it; tick Invert (the effect works outside the mask) for the other way round. Blur only the background, or brighten only a face, for example.</li>
<li><b>A path as a mask</b>: select a pen path or shape and the clip to cut, then Edit ▸ use the path as a mask (see [[guide:pen|The pen and paths]]).</li>
<li><b>Groups</b>: tick Bottom object is the mask on a group and the shape on its bottom track cuts every clip above it (a clipping mask); Invert mask does the opposite.</li>
</ul>"""),

    "guide:retouch": ("The Design page and still clips", """<h1>The Design page and still clips</h1>
<p>A <b>still clip</b> is one picture made of stacked layers, like a frame in Photoshop or Figma; the <b>Design page</b> is a set of panels made for working on them. A finished picture sits on the timeline like any other picture, but you can go back and change it at any time, and it stays sharp when enlarged.</p>
<h3>Making a still clip</h3>
<ul>
<li>Right-click an empty place on a picture track ▸ new blank still clip.</li>
<li>Or select some picture, text and shape clips, then right-click ▸ Make still clip: they become one picture, as they look at the playhead; clips that do not show at that moment are left out.</li>
</ul>
<p>Double-click a still clip to edit it. The timeline's place then shows a <b>list of layers</b> (on the Design page, the Layers panel): each clip is a layer, the top one in front; drag to reorder, hide or lock them. Esc goes back out.</p>
<h3>The Design page</h3>
<p>Switch to Design at the bottom middle of the window: the preview gets big, with the tool bar, layers and properties beside it. Whatever is open shows as layers: a still clip can be edited in the Layers panel; a timeline, a compound or a component can only be looked at, with the layers that are not at the playhead dimmed. Select a layer to see its properties; anything that would change it shows READ ONLY - to change it, go back to Edit (a component's parameters can be changed here). The Compound panel on this page lists still clips and still components only. Switching back to Edit puts the panels back as they were.</p>
<p>The tool bar, from the top:</p>
<ul>
<li><b>Select</b> ({{key:preview.select|V}}): select, move, scale and turn layers in the preview; it also ends pen and mask editing.</li>
<li><b>Pen</b> ({{key:preview.pen|P}}): draws paths (see [[guide:pen|The pen and paths]]).</li>
<li><b>Pencil</b> ({{key:preview.pencil|Shift+P}}): hold and drag to draw freehand; let go and it becomes a smooth path, closed when it ends near where it began (hold Alt as you let go to leave it open).</li>
<li><b>Text</b>: adds a text layer at the top.</li>
<li><b>Shape</b>: click it, then drag in the preview to draw the shape (Shift: a square, Alt: from the centre, a click alone: the default size); right-click the button, or hold it and drag down, for another shape.</li>
<li><b>Edit mask</b> ({{key:edit.mask_edit|Shift+M}}), and the switches for guides and outside the canvas.</li>
</ul>
<p>Shapes can be combined into one with the path operations (union, difference, intersection, exclusion); the original shapes stay and can still be changed (see [[guide:pen|The pen and paths]]).</p>
<h3>Saving as picture files</h3>
<p>Select one or more still clips on the timeline ▸ right-click ▸ Export still clip pictures, and pick a folder and a format. Each is saved at the size of its own canvas, named after the clip; where the clip sits on the timeline, its effects and its mask are left out.</p>
<h3>Batch crop pictures</h3>
<p>Tools ▸ Batch crop pictures: crops many pictures to one resolution (all 1920×1080, say). Drop pictures or folders on the window and each starts scaled to fill; pick one, drag it in the preview to place it and use the wheel to zoom, then save them all at once.</p>"""),

    "guide:text_layout": ("Typesetting text", """<h1>Typesetting text</h1>
<p>Beyond the font, size and colour, a text clip can set letter and line spacing, paragraphs and a text box, as a layout program does. It is all in the Properties panel: the <b>Parameter</b> tab has the common settings, the <b>Advanced text</b> tab the rarer ones. Every value can be keyframed.</p>
<h3>Spacing and slant</h3>
<ul>
<li><b>Font size</b>: how big the letters are. <b>Letter spacing</b>: between letters; <b>Line spacing</b>: between lines. Titles often get a little more letter spacing.</li>
<li><b>Bold</b>: makes the letters thicker, even for a font with no bold face (the outline is moved out a little; the letters' widths stay the same). If the font has a bold face, picking that font looks better.</li>
<li><b>Italic angle</b>: slants the letters (the font needs no italic). With Slant each line on, every line slants on its own; off, the whole text slants as one block.</li>
<li><b>Align</b>: left, centre, right, justified; <b>Vertical align</b> only matters when the text box has a fixed height.</li>
</ul>
<h3>Text box</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Text box</th><th>How it lays out</th></tr>
<tr><td>Auto width</td><td>The box is as wide as the text and never wraps (the default)</td></tr>
<tr><td>Auto height</td><td>A fixed width: text wraps at it, and the height grows with it</td></tr>
<tr><td>Fixed</td><td>A fixed width and height: the text wraps inside, at the top, middle or bottom</td></tr>
</table>
<p>With a fixed box, Auto-fit text on the Advanced text tab shrinks text that does not fit until it does, handy for titles of different lengths.</p>
<h3>The Advanced text tab</h3>
<ul>
<li><b>Display and truncation</b>: Letter case (all capitals, all small, capitalized words); Reveal % keyframed from 0 to 100 is a typewriter; Max characters and Max lines cut off the rest, optionally adding "…".</li>
<li><b>Character</b>: word spacing, baseline shift (moves letters up or down), letter width and height (squash or stretch them), superscript and subscript, small caps.</li>
<li><b>Paragraph</b>: first-line indent, space before and after paragraphs.</li>
<li>The last group: underline, strikethrough, and outline under fill (for when a thick outline covers the letters).</li>
</ul>
<p align="center"><img src="shot:mid_text_adv"></p>
<h3>Text variables</h3>
<p>Variable on the Parameter tab adds a named value (a whole number, a number, a colour, a time, text); write <code>{name}</code> in the text to show it. Variables keyframe: numbers count up step by step, so "{score} points" counting from 0 to 100, or a countdown, is easy. A time has a format such as <code>mm:ss</code>, a number its decimal places. Set a time's source to Elapsed time and it needs no keyframes: it shows how long the clip has been on screen. System time is the computer's clock: the preview shows the time now, and an exported video runs on second by second from the moment the export began. For just a part of it, write a format after the name: <code>{name:HH}</code> is the hour alone, <code>{name:yyyy}</code> the year; to use it as a number (the hand of a clock, say), use the Separate Time node.</p>
<h3>Text nodes</h3>
<p>Text Nodes… under the content box puts the words through a node graph before they are drawn. Original Text is what the content box says (its variables written in), the Variable node has a socket for each of the variables, and the string linked into Output is the text in the picture; it can also be put together without the original text. Untick Enable beside the button and the text is as it was; the graph stays.</p>
<ul>
<li>REC 00:01: the seconds of Scene Time → [[node:nodes/str_time|Format Time]] (style Custom, format <code>mm:ss</code>) → [[node:nodes/str_join|Join Strings]], with Original Text linked in before it.</li>
<li>A typewriter: Original Text → [[node:nodes/str_slice|Slice String]], its length from the frame of Scene Time.</li>
</ul>
<p>The line under the button is the result at this frame; when the graph is linked up wrongly the picture keeps the original text and the line says why. Ctrl + Shift + click on a node shows its own result in the preview; again: its next output, and at last the whole text. Exports are not changed by it.</p>
<p>[[guide:text_anim|Text animators]], which move every letter on its own (flying in by letter, waves), are in Advanced.</p>"""),

    "guide:curves": ("Keyframe curves and the Keyframes panel", """<h1>Keyframe curves and the Keyframes panel</h1>
<p>How does a value get from one keyframe to the next? At one steady speed (linear), or starting and stopping slowly (ease in and out)? This "how" decides whether an animation looks natural. There are three places to set it.</p>
<h3>The quickest: Curve in the Properties panel</h3>
<p>With the playhead on a keyframe, Keyframes ▸ Curve at the bottom of the Properties panel picks Linear, Ease in, Ease out or Ease in-out: how the value changes from this keyframe to the next.</p>
<h3>The Keyframe curves panel</h3>
<p>Each parameter of the selected clip is drawn as a curve: time across, value up.</p>
<ul>
<li>Tick the parameters to show in the list on the left; Normalize stretches every curve to the same height for comparing; Rows gives each parameter a row; Speed shows how fast the value changes.</li>
<li>Click a keyframe to select it (Ctrl / Shift add, drag a box on empty space); drag to change its time and value (Shift: time only, Alt: value only); double-click adds one, Delete removes.</li>
<li>The round handles beside a selected keyframe set the speed: dragging them is easing. Hold Shift for steps of 45° (level, slanting, upright).</li>
<li>The buttons below apply at once: Linear, Ease in, Ease out, Ease in-out, Back; the Easing menu has more (Sine, Quad, Cubic…); or type a CSS <code>cubic-bezier(…)</code> and press Apply. My curves are the ones saved in Tools ▸ cubic-bezier editor.</li>
<li>Keys: {{key:curve.left|←}} / {{key:curve.right|→}} move the selected keyframes by a frame, {{key:curve.up|↑}} / {{key:curve.down|↓}} by a step of value; with Shift ({{key:curve.left10|Shift+←}} / {{key:curve.right10|→|Shift+Right}}, {{key:curve.up10|Shift+↑}} / {{key:curve.down10|Shift+↓}}) ten at a time. {{key:curve.copy|Ctrl+C}} copies, {{key:curve.paste|Ctrl+V}} pastes at the playhead.</li>
<li>With several clips selected, tick Edit together: the other clips' keyframes on the same parameter, less than a frame apart, change with them (each keeping its own difference in value).</li>
</ul>
<h3>The Keyframes panel</h3>
<p>The Keyframes panel (beside the timeline) shows each parameter of the clip as a row, its keyframes a line of diamonds, like DaVinci Resolve's Keyframes. It suits tidying the timing of many keyframes at once. A clip with a <b>speed curve</b> has one more row at the top, Speed curve: its points can be dragged, added and deleted, and ∿ opens its graph, where dragging up and down changes the speed. The first and last points stay at the clip's ends; when you let go, the clip's length follows.</p>
<p align="center"><img src="shot:mid_keysheet"></p>
<ul>
<li>◀ ◆ ▶ at the left of each row: the previous keyframe, add or remove one at the playhead, the next one; ↺ removes every keyframe, back to the default value.</li>
<li>Clicking, box-selecting and dragging work as in the curves panel; double-click on a row adds a keyframe; Animated only hides parameters without animation.</li>
<li><b>{{key:keysheet.scale|S}}</b>: the selected keyframes spread out from or close in on the playhead (pointer to the right: further apart); a click sets them, Esc cancels. Handy to make a whole animation faster or slower.</li>
<li>Right-click a keyframe: align to the playhead, align to the earliest one, space evenly, reverse in time, simplify (removes keyframes that add nothing), smooth automatically. Give the ones you use often a key under Keyframes panel in [[set:shortcuts|Settings ▸ Shortcuts]], then select keyframes and press it.</li>
<li>Right-click a parameter's name: what happens after its last keyframe: Hold, Loop, Ping-pong (back and forth), Linear. Make one turn and Loop it for something that spins for ever.</li>
<li>Curve switches to the curve editor.</li>
</ul>"""),

    "guide:motion_blur": ("Motion blur", """<h1>Motion blur</h1>
<p>A real camera smears anything that moves fast. Animated movement is sharp in every frame and can look jerky; <b>motion blur</b> smooths it.</p>
<h3>Adding it</h3>
<ol>
<li>Select a clip that moves (text, pictures and compounds all work).</li>
<li>Drag Motion blur from Blur in the VFX panel onto the clip.</li>
<li>Play it: it blurs only while things move, and is sharp when they stop.</li>
</ol>
<p>It blurs <b>anything that moves</b> in the clip: keyframed position, scale and rotation, text and shape animation, the clips inside a compound, and a video's own pictures.</p>
<h3>Settings</h3>
<ul>
<li><b>Shutter angle</b>: how long the smear is. 180° (the default) is half a frame, as on a usual camera; 360° is a whole frame, more blur; 0 is none.</li>
<li><b>Samples</b>: how many times the clip is drawn over the shutter time and averaged. More is smoother but slower; raise it when very fast movement shows separate copies.</li>
</ul>
<p>Directional blur in the effects list is something else: it always smears in one direction, moving or not.</p>"""),

    "guide:particles": ("Particles and audio visualizers", """<h1>Particles and audio visualizers</h1>
<p>Two kinds of objects that move by themselves: <b>particles</b> are lots of small dots (sparks, snow, fireworks, glints), and an <b>audio visualizer</b> is a picture that dances to sound.</p>
<h3>Particles</h3>
<ol>
<li>Basic objects panel ▸ Particles has Particle system, Sparks, Firework shell, Magic sparkles and Picture particles; drag one onto the timeline.</li>
<li>They start with <b>0 particles</b>: raise Particles under Properties ▸ Parameter to see them (the thumbnails show them set up).</li>
<li>Play it, then adjust the other settings. Each has its ◆ for keyframes.</li>
</ol>
<p>There are many settings; these are the ones used most:</p>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Setting</th><th>What it does</th></tr>
<tr><td>Emission</td><td>Continuous (always emitting) or Bursts (a puff every few seconds)</td></tr>
<tr><td>Life (s)</td><td>How long each particle lives</td></tr>
<tr><td>Time offset (s)</td><td>Starts as if it had been emitting this long, so the clip does not begin empty</td></tr>
<tr><td>Shape, position</td><td>Where they come from: point, line, circle, rectangle, picture, sphere</td></tr>
<tr><td>Direction, spread angle, start speed</td><td>Which way, how spread out, how fast</td></tr>
<tr><td>Gravity, wind, air drag, turbulence</td><td>How they drift afterwards; Ground makes them bounce off a floor</td></tr>
<tr><td>Shape (look), size, end size</td><td>What each particle looks like: soft dot, solid dot, square, polygon, star, line, picture</td></tr>
<tr><td>Color, fade in, fade out, additive, twinkle</td><td>The colour is a gradient that a particle goes through as it ages</td></tr>
<tr><td>Trail segments, children</td><td>A trailing tail; more small particles born when one dies (that is a firework)</td></tr>
<tr><td>Seed</td><td>Another set of random places; the same seed always gives the same result</td></tr>
</table>
<p>In a 3D scene, particles are drawn through the camera's perspective (see [[guide:scene3d|3D scenes and cameras]]).</p>
<h3>Audio visualizers</h3>
<ol>
<li>Edit ▸ Add audio visualizer and pick a kind: Spectrum Bars, Smooth Filled Waveform, Wave (the sound's line), Oscilloscope, Vectorscope (how wide the stereo is), Spectrogram.</li>
<li>It is added at the playhead, listening to the first track with sound.</li>
<li>In the Properties panel, change what it listens to (a sound file, a compound or a track), which channel, the colours, the bars' width and gap, whether it curls into a circle, the frequency range, and how fast it rises and falls.</li>
</ol>
<p>It is a picture clip, so it can be scaled and given effects and masks.</p>"""),

    "guide:scene3d": ("3D scenes and cameras", """<h1>3D scenes and cameras</h1>
<p>Ordinary clips lie flat on the picture. In a <b>3D scene</b> each clip becomes a flat plane in space, with depth (Z) and turns in three dimensions, seen through a <b>camera</b> in perspective: as the camera moves in, near things grow faster than far ones, and the picture has depth.</p>
<h3>Making a 3D scene</h3>
<ul>
<li>Basic objects panel ▸ 3D ▸ 3D scene: drag it onto the timeline and double-click it to put clips in.</li>
<li>Or select some clips, then right-click ▸ Make 3D scene to put them into a new one.</li>
<li>Groups and compounds can do it too: tick Enabled under Camera in the Properties panel and the clips inside become 3D.</li>
</ul>
<p>Clips in a scene get <b>Position Z</b> (positive is further away) and <b>Rotation X, Rotation Y</b> (tipping forward and back, turning left and right) on the Properties panel's Transform tab.</p>
<h3>The camera</h3>
<p>Select the scene clip; under Camera in the Properties panel:</p>
<ul>
<li><b>Position</b> X / Y / Z: where the camera is; <b>Target</b> X / Y / Z: where it looks. Keyframe the position for dolly moves and orbits.</li>
<li><b>Field of view °</b>: small is like a telephoto lens (flat, compressed), large like a wide angle (strong perspective).</li>
<li><b>Aperture (0 = off)</b> and <b>Focus distance</b>: with an aperture above 0, things blur the further they are from the focus distance, like a real lens.</li>
</ul>
<p>A <b>Camera</b> can also be dragged into a scene from Basic objects ▸ 3D: it is an object whose 3D position is where it stands, and Look at keeps it pointed at a clip. A scene looks through the topmost camera that is playing, so cameras at different times are cuts between shots.</p>
<h3>The 3D view</h3>
<p>Inside a scene, press 3D at the top of the preview to look at the whole scene from outside, as in Blender: middle-drag orbits, Shift+middle-drag pans, Ctrl+middle-drag or the wheel moves nearer or farther; number pad 1 / 3 / 7 look from the front, right and top, 0 goes back to what the camera sees, Home shows the whole scene. Click a plane to select it; the arrows move it, the boxes scale it, the rings turn it. It is only a view for editing and is never exported.</p>
<p>Solid text and shapes, lights, shadows, imported 3D models and parenting are in Advanced.</p>"""),

    "guide:beats": ("Beat alignment", """<h1>Beat alignment</h1>
<p>For music videos and beat-synced edits, you want every cut to land on a beat of the music. Tell KiaseCut the music's tempo (BPM) and its beats become grid lines on the timeline that things snap to.</p>
<h3>Turning on BPM snapping</h3>
<ol>
<li>Select the music clip, open the Beats panel and tick Use BPM snapping (or press {{key:edit.toggle_beat|Alt+B}}).</li>
<li>Type the <b>BPM</b> (beats per minute). KiaseCut does not detect it by itself; get it from the music's details or another tool.</li>
<li>First beat at is when the first beat comes in the sound: play it and adjust until the grid lines sit on the drum hits.</li>
</ol>
<p>Beat ticks appear above the clip, and moving and trimming clips, keyframes and the playhead snap to the beats.</p>
<ul>
<li><b>Division</b>: splits each beat into 1/2, 1/3, 1/4 or 1/6, or keeps only every 2nd or 4th beat (BPM ÷2: 180 becomes 90, the typed BPM unchanged).</li>
<li><b>Meter</b>: beats to a bar; the first beat of each bar has a longer tick.</li>
<li>Turning it off keeps the numbers; Reset deletes them.</li>
</ul>
<h3>Keys that do it all at once</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Key</th><th>What it does</th></tr>
<tr><td>{{key:edit.toggle_beat|Alt+B}}</td><td>Turns BPM snapping on or off for the selected sound clips together</td></tr>
<tr><td>{{key:edit.snap_beats|Alt+Q}}</td><td>Snap ends to beats: the start and end of each selected clip move to the nearest beat</td></tr>
<tr><td>{{key:edit.shuffle|Alt+R}}</td><td>Shuffle order: the selected clips swap places at random on their tracks, gaps kept (different every time)</td></tr>
<tr><td>{{key:edit.beat_editor|Alt+Shift+B}}</td><td>The advanced alignment editor (below)</td></tr>
</table>
<p>The Edit menu also has Reverse track order (upside down): clips stacked on top of each other get their tracks in the opposite order.</p>
<p>A common way: line up a pile of pictures on one track, select them all and press {{key:edit.snap_beats|Alt+Q}} so they all land on beats, then {{key:edit.shuffle|Alt+R}} to shuffle them.</p>
<h3>The alignment editor (beats)</h3>
<p>Edit ▸ Advanced alignment editor ({{key:edit.beat_editor|Alt+Shift+B}}). Above is the sound's waveform, and the small picture below is the whole of the sound: the bright part is what the clip uses, and the blue box is the range seen above; click or drag to move it.</p>
<ul>
<li>Wheel: scroll sideways. Ctrl+wheel: zoom. Middle-drag: move the view (Ctrl+middle: zoom).</li>
<li>Speed points and tempo change points: double-click or right-click the waveform to add one, drag to adjust (hold Alt for no snapping). With one selected, change its numbers at the top; Delete removes it.</li>
</ul>"""),

    "guide:export_more": ("More export options", """<h1>More export options</h1>
<p>[[guide:start_export|Exporting a video]] in Getting started exports with the defaults. This page covers the other options: other formats, exporting one part, a transparent background, sound only, and each track's sound on its own.</p>
<h3>Formats</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Format</th><th>When to use it</th></tr>
<tr><td>MP4 · H.264</td><td>Uploading, sharing, phones: it plays almost anywhere (the default)</td></tr>
<tr><td>MP4 · H.265 / HEVC</td><td>The same quality in a smaller file, though older devices may not play it</td></tr>
<tr><td>MOV · ProRes 422</td><td>To go on editing it in another editor</td></tr>
<tr><td>MOV · ProRes 4444, Animation, PNG</td><td>Video with a transparent background (titles, effects material) for another editor to lay over its picture</td></tr>
<tr><td>WebM · VP9</td><td>For web pages; can be transparent</td></tr>
<tr><td>MKV · FFV1</td><td>Keeping it with no loss at all (very large files)</td></tr>
<tr><td>GIF</td><td>Short animated pictures and stickers</td></tr>
<tr><td>PNG sequence</td><td>One PNG per frame, can be transparent</td></tr>
<tr><td>WAV, FLAC, MP3, M4A</td><td>Sound only</td></tr>
</table>
<h3>Range, frame rate, resolution</h3>
<ul>
<li><b>Range</b>: the marked range exports only from the in to the out point (mark them with {{key:play.mark_in|I}} / {{key:play.mark_out|O}} on the timeline, see [[guide:editing|Timeline basics]]).</li>
<li><b>Frame rate</b> and <b>Resolution</b> can differ from the project's: a KiaseCut project is not tied to one frame rate or size, so a 4K project can export a small 1080p file, and a 30 fps project 60 fps (animation and keyframes get smoother; video footage gains no new frames).</li>
<li><b>Quality</b>: high, standard, small file; lossless formats do not have it.</li>
</ul>
<h3>Advanced export options</h3>
<ul>
<li><b>Transparent background</b>: where there is nothing, it is see-through. Only formats that can be transparent allow it.</li>
<li><b>Include the mix</b>: whether the video has sound.</li>
<li><b>Multitrack</b>: each sound track becomes an audio stream of its own in the video, so another editor can set their volumes apart.</li>
<li><b>Stems</b>: each sound track is also saved as a sound file of its own, for a mixer or a later remix.</li>
</ul>
<p align="center"><img src="shot:mid_export_more"></p>
<h3>Faster</h3>
<p>With an NVIDIA graphics card, H.264 and H.265 are encoded on the card by themselves, several times faster (the switch is [[set:system/gpu|GPU acceleration in Settings ▸ System]]). While exporting, the preview shows the progress, the time left and a button to stop.</p>"""),
}
