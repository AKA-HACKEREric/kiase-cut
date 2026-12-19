"""Reference: "I want to…" and Common problems - the same pages, with the same parts, as wikiref.py."""

GUIDES_REF = {
    "guide:want": ("I want to…", """<h1>I want to…</h1>
<p>When you know what you want to do but not what the feature is called, look here. Each row links to the page that teaches it.</p>
<h3>Cutting</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>I want to…</th><th>How</th></tr>
<tr><td>cut out a sentence said wrong in the middle and close the gap</td><td>{{key:edit.split|Ctrl+B}} where it starts, move the playhead to where it ends and press {{key:edit.trim_left_ripple|Q}} ([[guide:start_cut|Cutting: split, delete, ripple trim]])</td></tr>
<tr><td>delete a clip without leaving a gap</td><td>{{key:edit.ripple_delete|Shift+Delete}}, ripple delete ([[guide:start_cut|Cutting: split, delete, ripple trim]])</td></tr>
<tr><td>work on a video's sound on its own</td><td>Detach audio ([[guide:sound_basic|Sound: detach, normalize, noise reduction]])</td></tr>
<tr><td>make a part faster, slower or hold still</td><td>The Time tab of Properties: speed, freeze frame ([[guide:speed|Speed]])</td></tr>
<tr><td>swap a clip's media and keep its effects and keyframes</td><td>Hold Alt and drag the new media onto the clip ([[guide:project|Projects and media]])</td></tr>
<tr><td>move several clips together and give them effects together</td><td>Group, {{key:edit.group|Ctrl+G}} ([[guide:compound|Compounds and groups]])</td></tr>
<tr><td>use a finished part again in several places</td><td>Compound clips ([[guide:compound|Compounds and groups]]), components ([[guide:components|Components]])</td></tr>
<tr><td>cut to the beat of the music</td><td>The Beats panel and {{key:edit.toggle_beat|Alt+B}} ([[guide:beats|Beat alignment]])</td></tr>
<tr><td>make an upright video for phones</td><td>Pick 1080 × 1920 portrait for a new project ([[guide:start_project|Your first project]])</td></tr>
</table>
<h3>Text</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>I want to…</th><th>How</th></tr>
<tr><td>add a line of text</td><td>{{key:edit.text|Ctrl+T}} ([[guide:start_text|Adding text]])</td></tr>
<tr><td>give text an outline, a shadow or a box</td><td>The Look tab ([[guide:text_style|Text styles]])</td></tr>
<tr><td>make subtitles</td><td>[[guide:subtitles|Subtitles]]</td></tr>
<tr><td>type text out letter by letter</td><td>Keyframe Reveal % on the Advanced text tab ([[guide:text_layout|Typesetting text]])</td></tr>
<tr><td>fly every letter in on its own, or wave them</td><td>[[guide:text_anim|Text animators]]</td></tr>
<tr><td>show a running timer on the picture</td><td>Nodes: Scene Time → Format Time → Text ([[guide:nodes_data|String, math and list nodes]])</td></tr>
<tr><td>use the same text style in other projects</td><td>Save it to My Library ([[guide:text_style|Text styles]])</td></tr>
<tr><td>fix fonts missing when a project opens</td><td>Font mapping ([[guide:library|My Library and font replacement]])</td></tr>
</table>
<h3>Picture</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>I want to…</th><th>How</th></tr>
<tr><td>change colours, blur, distort</td><td>Add an effect ([[guide:effects|Adding an effect]])</td></tr>
<tr><td>remove a green screen</td><td>Effects ▸ Keying ▸ Chroma key ([[guide:effects|Adding an effect]])</td></tr>
<tr><td>show only part of the picture, or cut a hole</td><td>Masks ([[guide:masks|Masks]])</td></tr>
<tr><td>blur only one part of the picture (a face, say)</td><td>An effect's own mask ([[guide:masks|Masks]])</td></tr>
<tr><td>put a small picture over a big one</td><td>Put it on a higher track, shrink it in the preview and drag it to a corner ([[guide:preview|Preview and properties]])</td></tr>
<tr><td>have a transition between two clips</td><td>Drag one from the Transition panel onto the junction, or hold Shift while dragging a clip over the other ([[guide:transitions|Transitions]])</td></tr>
<tr><td>give fast things a trail</td><td>[[guide:motion_blur|Motion blur]]</td></tr>
<tr><td>have sparks, confetti, floating lights</td><td>[[guide:particles|Particles and audio visualizers]]</td></tr>
<tr><td>turn the picture in space, with depth of field</td><td>[[guide:scene3d|3D scenes and cameras]]</td></tr>
<tr><td>have solid text with thickness, and shadows</td><td>[[guide:objects3d|3D objects, lights, shadows and parenting]]</td></tr>
<tr><td>draw shapes of my own, or trace a path</td><td>The pen, {{key:preview.pen|P}} ([[guide:pen|The pen and paths]])</td></tr>
</table>
<h3>Animation</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>I want to…</th><th>How</th></tr>
<tr><td>move, grow or fade something</td><td>Keyframes ([[guide:keyframes|Your first animation: keyframes]])</td></tr>
<tr><td>make a move start fast and end slow, or bounce</td><td>Keyframe curves ([[guide:curves|Keyframe curves and the Keyframes panel]])</td></tr>
<tr><td>keep something shaking or blinking</td><td>An LFO ([[guide:driven|LFOs and global parameters]])</td></tr>
<tr><td>make something jump with the music</td><td>A global parameter's ♪ ([[guide:driven|LFOs and global parameters]])</td></tr>
<tr><td>move along a path</td><td>Follow path ([[guide:pen|The pen and paths]])</td></tr>
<tr><td>change many things together, or move them by a formula</td><td>[[guide:expr|Expressions]]</td></tr>
</table>
<h3>Sound</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>I want to…</th><th>How</th></tr>
<tr><td>make the music quieter, fade it in and out</td><td>The volume line and volume keyframes ([[guide:start_music|Music and volume]])</td></tr>
<tr><td>make every part about as loud</td><td>Normalize ([[guide:sound_basic|Sound: detach, normalize, noise reduction]])</td></tr>
<tr><td>remove a background hum</td><td>Noise reduction ([[guide:sound_basic|Sound: detach, normalize, noise reduction]])</td></tr>
<tr><td>have the music go quieter whenever someone speaks</td><td>A compressor's side-chain ([[guide:sound_routing|Routing, side-chains and sound nodes]])</td></tr>
<tr><td>change a whole track at once, or give it effects</td><td>The Audio page and the mixer ([[guide:sound|The Sound page and the mixer]])</td></tr>
</table>
<h3>Exporting and files</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>I want to…</th><th>How</th></tr>
<tr><td>make an MP4</td><td>{{key:file.export|Ctrl+E}} ([[guide:start_export|Exporting a video]])</td></tr>
<tr><td>export only one part</td><td>The marked range ([[guide:export_more|More export options]])</td></tr>
<tr><td>have a video with a see-through background</td><td>[[guide:export_more|More export options]]</td></tr>
<tr><td>save one picture as a cover</td><td>{{key:file.export_still|Ctrl+Shift+E}} ([[guide:start_export|Exporting a video]])</td></tr>
<tr><td>bring in work from Jianying (CapCut) or Lunacy</td><td>[[guide:import|Importing from other programs: CapCut, Lunacy]]</td></tr>
<tr><td>swap timelines with Resolve, Premiere, Final Cut, Kdenlive, Shotcut</td><td>[[guide:import|Importing from other programs: CapCut, Lunacy]]</td></tr>
<tr><td>go on editing on another computer</td><td>File ▸ Collect media into project folder, then move the whole project folder ([[guide:start_trouble|When something goes wrong]])</td></tr>
</table>
<p>If it is not here, use the search field on the left, or see [[guide:faq|Common problems]].</p>"""),

    "guide:faq": ("Common problems", """<h1>Common problems</h1>
<p>Look here first when something goes wrong or cannot be found.</p>
<h3>I did something wrong and want to go back</h3>
<p>Press {{key:edit.undo|Ctrl+Z}} again and again to go back, {{key:edit.redo|Ctrl+Y}} to go forward again. {{setting:autosave_min|Every 5 minutes}} the program also keeps an autosave of its own ([[guide:start_project|Your first project]]).</p>
<h3>A clip is red and says its media is missing</h3>
<p>The original file was moved, renamed or deleted. In the "Missing assets" window that opens with the project, press "Locate…" to link it again; tick "Copy found files into the project's Media folder" and it will not happen again ([[guide:start_trouble|When something goes wrong]]).</p>
<h3>No sound</h3>
<ul>
<li>Is the speaker button at the left of the track off?</li>
<li>Is the clip's volume line pulled to the bottom?</li>
<li>Check the preview volume in the preview's "Playback settings".</li>
</ul>
<h3>The preview is choppy</h3>
<p>Change "1×" under the preview to 1/2× or Auto; long videos get proxies by themselves; if it is still choppy, check whether the CPU is drawing ([[guide:smooth|A choppy preview: proxies and preview quality]]). None of this changes the quality of an export.</p>
<h3>The export failed</h3>
<ul>
<li>The "Export failed" window says why: read it first.</li>
<li>Check that the disk you save to has space left.</li>
<li>Try another format or resolution ([[guide:export_more|More export options]]). When encoding on an NVIDIA card fails, the program tries again on the CPU by itself.</li>
<li>If it still fails, report it, with the message from the window (see below).</li>
</ul>
<h3>Exporting takes long</h3>
<p>Every frame is drawn again, and the more effects, the longer it takes; that is normal ([[guide:start_export|Exporting a video]]). With an NVIDIA card, H.264 and H.265 are encoded on the card, much faster ([[guide:export_more|More export options]]).</p>
<h3>A panel is gone, or the panels are in a mess</h3>
<p>The Window menu opens every panel again; "Window ▸ Reset current layout" brings back the layout's own arrangement. When one panel fills the whole window, point at it and press {{key:window.panel_maximize|Ctrl+Space}} ([[guide:overview|Panels and layouts]]).</p>
<h3>A shortcut does nothing</h3>
<ul>
<li>While you type in a field, keys go to the field: press Esc or click outside it first.</li>
<li>Keys for the preview, the timeline and the node editor work while the mouse is over that panel ([[guide:preview|Preview and properties]]).</li>
<li>The key may have been changed: see [[keys|All shortcuts]], or change it back in [[set:shortcuts|Settings ▸ Shortcuts]] ([[guide:settings|Settings]]).</li>
</ul>
<h3>Fonts are missing when a project opens</h3>
<p>The project was made on another computer or system, with fonts this one does not have. The window that opens lets you pick a stand-in for each ([[guide:library|My Library and font replacement]]).</p>
<h3>The program crashed</h3>
<p>Open KiaseCut again; it asks whether to recover the autosave: press "Recover", then save with {{key:file.save|Ctrl+S}} ([[guide:start_trouble|When something goes wrong]]).</p>
<h3>The computer has its own graphics card, but the built-in one is used</h3>
<p>"In use" under [[set:system/gpu_used|Settings ▸ System]] says which card is used; change it with the [[set:system/adapter|"Graphics card" menu]] on the same page ([[guide:settings|Settings]]).</p>
<h3>I want the interface in Chinese</h3>
<p>[[set:general/language|Settings ▸ General ▸ Language]]; it takes effect when the program is opened again ([[guide:settings|Settings]]).</p>
<h3>On Android</h3>
<p>The Android version is not stable yet: save often. If it cannot read files, check that "All files access" is on for KiaseCut in the system settings ([[guide:start_android|The Android version]]).</p>
<h3>Reporting a problem</h3>
<p>Open an issue on KiaseCut's GitHub: what you did, what happened, and which system you use. The records of a crash are in KiaseCut/crashReport in your Documents; attach them too.</p>"""),
}
