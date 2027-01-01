"""English of the guides of the 剪輯 section and the overview (wikidata.GUIDES); wikidata_en.py puts them together with the others."""

GUIDES_EDIT = {
    "guide:overview": ("Panels and layouts", """<h1>Panels and layouts</h1>
<p>KiaseCut's window is made of <b>panels</b>. [[guide:start_screen|The screen]] in Getting started showed the five most important ones; this page covers all of them, and how to arrange them your way.</p>
<h3>Pages</h3>
<p>At the bottom of the window, in the middle, are three pages: Edit is where you usually edit; Sound holds the mixer and the sound effects ([[guide:sound|The Sound page and the mixer]]); Design is for making one picture (like Photoshop), with a tool bar and layers. Changing pages does not change the project, only the set of panels.</p>
<h3>All the panels</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Panel</th><th>What it does</th></tr>
<tr><td colspan="2">The panels for browsing are split by <b>kind</b>, and each has Project / My Library / Built-in at its top: Project is what is in this project, My Library your own folder (usable in every project), Built-in what comes with KiaseCut.</td></tr>
<tr><td>Media</td><td>Videos, pictures, sound. Project: the imported files (in folders if you like); My Library: the videos, pictures and sounds you keep in the Library. Drag them onto the timeline, or double-click to add at the playhead.</td></tr>
<tr><td>Basic objects</td><td>Built-in: solid colours, gradients, shapes, text styles, Audio Visualizers, particles; My Library: the text styles you saved.</td></tr>
<tr><td>VFX</td><td>Effects. Built-in: the effects list; Project: shared node effects and path effects (VFX Nodes); My Library: your own effects (.glsl) and effect presets. Drag one onto a clip to add it.</td></tr>
<tr><td>Compound</td><td>The project's compounds and timelines (on the Design page, still clips and still components only).</td></tr>
<tr><td>Sound effect presets</td><td>Ready-made sound effects (noise reduction and more); drag one onto a clip with sound.</td></tr>
<tr><td>Preview</td><td>Shows the result. Click, drag, scale and rotate clips right here.</td></tr>
<tr><td>Properties</td><td>Every value of the selected clip: position, scale, opacity, blend mode…, each with a ◆ beside it for keyframes.</td></tr>
<tr><td>Effects</td><td>The effects on the selected clip and their settings.</td></tr>
<tr><td>Mask, Beats, Subtitles</td><td>Usable when a clip they suit is selected: masks, beat alignment, editing subtitles all at once ([[guide:subtitles|Subtitles]]).</td></tr>
<tr><td>Keyframe curves</td><td>A curve editor for how keyframes change in between (ease in and out, bounce…).</td></tr>
<tr><td>Keyframes</td><td>The selected clips' keyframes in a sheet, to select, move and scale many at once.</td></tr>
<tr><td>Global parameters</td><td>Parameters of your own (numbers, colours, text, fonts…) that can be bound to clips' settings and adjusted all together. See [[guide:driven|LFOs and global parameters]].</td></tr>
<tr><td>Nodes</td><td>The node editor: build your own effects from nodes. See [[sec:nodes|Nodes]].</td></tr>
<tr><td>Utilities, Layers</td><td>The Design page's tool bar and list of layers. The tool bar can be opened on the Edit page too, from the Window menu.</td></tr>
<tr><td>Timeline</td><td>Tracks and clips.</td></tr>
</table>
<h3>Moving, floating and enlarging panels</h3>
<ul>
<li><b>Drag a panel's title bar or tab</b>: the places it can go light up (a cross in the middle of a panel, the edges of panels and of the window); let go to move it there; on a tab bar it joins that group as a tab.</li>
<li>Let go where nothing lights up and the panel <b>floats</b> in a small window of its own, which can go to another screen. The float button on a panel's title bar (or a double-click on the title) floats it too; again, and it docks back.</li>
<li>Drag the lines between panels to resize them.</li>
<li><b>{{key:window.panel_maximize|Ctrl+Space}}</b>: the panel under the pointer fills the whole window for now; press it again to go back. Handy for a close look at the preview or the timeline.</li>
<li>A panel's ✕ closes it; the Window menu lists every panel, ticked when open, and reopens closed ones.</li>
</ul>
<h3>Layouts</h3>
<p>How the panels are arranged is a <b>layout</b>, picked under Window ▸ Layouts. Each layout keeps the arrangement you left it in, so switching away and back finds it as you arranged it. The Edit and Design pages have layouts of their own: one can be picked only on the page it was saved on.</p>
<ul>
<li>Window ▸ Save as new layout…: keeps the arrangement as a layout with a name.</li>
<li>Window ▸ Save current layout: overwrites your own layout (a built-in one is saved as a new one instead).</li>
<li>Window ▸ Reset current layout: back to how it was made, when things got messy.</li>
<li>{{key:window.layout_next|Ctrl+PgDn}} / {{key:window.layout_prev|Ctrl+PgUp}}: the next / previous layout.</li>
</ul>
<h3>Words to tell apart</h3>
<ul>
<li><b>Clip</b>: a block on the timeline; it can be a video, picture, sound, text, built-in object or compound.</li>
<li><b>Compound</b>: a group of clips wrapped into one clip that can be reused; change what is inside and every place that uses it changes too.</li>
<li><b>Still clip</b>: a picture made in an editor by stacking layers, as in Photoshop.</li>
<li><b>Component</b>: a compound with parameters (a title, transition or subtitle bar) that you fill in each time you use it.</li>
<li><b>Effect</b>: processing applied to a clip, such as blur or grading. Each effect is really a small GPU program (a filter); a <b>node effect</b> is one built from nodes.</li>
<li><b>VFX Node</b>: one node effect or path effect shared by several clips. The project's VFX Node list has two tabs, Visual and Path, and can have folders (right-click ▸ New folder; drag into one, or right-click ▸ Move to folder). A folder is on the tab of what it holds; an empty one is on both.</li>
</ul>
<h3>Try it yourself</h3>
<ol>
<li>Drag the Effects panel out to float, then put it back.</li>
<li>With the pointer over the preview press {{key:window.panel_maximize|Ctrl+Space}}, then press it again.</li>
<li>Arrange the panels the way you like and save it as a new layout.</li>
</ol>"""),

    "guide:controls": ("Controls at a glance: mouse and shortcuts", """<h1>Controls at a glance: mouse and shortcuts</h1>
<p>Most of KiaseCut's habits are Blender's: <b>the left button does things, the middle button moves the view, the right button opens menus, and the wheel zooms or scrolls</b>; Ctrl, Shift and Alt change what these mean. Remember these and they work in almost every view.</p>
<h3>Whose habits: a rule for each area</h3>
<p>KiaseCut borrows habits from several programs. Each area follows one of them, and where they clash this table decides:</p>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Where</th><th>Follows</th><th>Examples</th></tr>
<tr><td>Objects and views: preview, node editor, curve editor, middle button, right-click menus</td><td>Blender</td><td>{{key:preview.grab_move|G}} / {{key:preview.grab_rotate|R}} / {{key:preview.grab_scale|S}} to grab, rotate and scale; {{key:node.add_menu|Shift+A}} adds a node; Tab goes in and out of groups and compounds; middle-drag moves the view</td></tr>
<tr><td>The mouse on the timeline</td><td>FL Studio</td><td>The wheel scrolls the tracks, Ctrl+wheel zooms time, right-drag selects a stretch of time (in and out points)</td></tr>
<tr><td>Keys for editing actions</td><td>Premiere / CapCut</td><td>{{key:edit.split|Ctrl+B}} split, {{key:edit.trim_left_ripple|Q}} / {{key:edit.trim_right_ripple|W}} trim, {{key:play.mark_in|I}} / {{key:play.mark_out|O}} in and out points, {{key:play.prev_edit|↑}} / {{key:play.next_edit|↓}} edit points, {{key:play.snap|N}} snapping</td></tr>
</table>
<p>These are also the same everywhere:</p>
<ul>
<li><b>Shift+wheel</b> always scrolls sideways.</li>
<li><b>{{key:play.leave_compound|Esc}}</b> leaves what you are doing and keeps what you made (a pen path, text typed on the preview, going up out of a compound). Only in the middle of a drag, a grab (G) or pulling a wire does Esc cancel and put things back. While typing in a number field, Esc throws away what you typed.</li>
<li><b>{{key:edit.deselect|Ctrl+D}}</b> deselects; with nothing to deselect it clears the in and out points. <b>{{key:edit.duplicate|Shift+D}}</b> duplicates.</li>
</ul>
<h3>What the three buttons do</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Button</th><th>Normally</th></tr>
<tr><td>Left</td><td>Select, drag, pull wires, scale by a corner; holding and dragging on a number field changes the value</td></tr>
<tr><td>Middle (press the wheel)</td><td>Hold and drag to <b>move the view</b> (a hand cursor); Ctrl+middle-drag zooms</td></tr>
<tr><td>Right</td><td>Opens a menu on clips, tracks, nodes or empty space; holding it and dragging on the timeline selects a stretch of time (from the in point to the out point)</td></tr>
<tr><td>Wheel</td><td>Depends on the view: scrolls up and down on the timeline, zooms in the preview and node editor (table below)</td></tr>
</table>
<h3>The wheel and middle button in each view</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>View</th><th>Wheel</th><th>Shift+wheel</th><th>Ctrl+wheel</th><th>Alt+wheel</th><th>Middle-drag</th><th>Ctrl+middle-drag</th></tr>
<tr><td>Timeline</td><td>Scroll tracks up and down</td><td>Scroll sideways</td><td>Zoom time (around the cursor)</td><td>Change the height of all tracks</td><td>Move the view</td><td>Zoom</td></tr>
<tr><td>Preview</td><td>Zoom (around the cursor)</td><td>—</td><td>—</td><td>—</td><td>Move the picture</td><td>Drag up and down to zoom</td></tr>
<tr><td>Node editor</td><td>Zoom (around the cursor)</td><td>Scroll sideways</td><td>Scroll up and down</td><td>Over a curve inside a node: zooms that curve</td><td>Move the view (Alt+middle: move the preview picture behind)</td><td>—</td></tr>
<tr><td>Curve editor</td><td>Scroll up and down</td><td>Scroll sideways</td><td>Zoom time</td><td>Zoom values</td><td>Move the view</td><td>Zoom</td></tr>
</table>
<p>Touchpad: sliding two fingers moves the view, and pinching zooms (preview and node editor).</p>
<h3>Anywhere that scrolls: middle-drag</h3>
<p>In panels, lists, text boxes and dialogs, whenever the content does not fit, hold the middle button and drag to pull it across; no need to find a scroll bar. When you reach an edge the cursor carries on from the other side, so you never stop for lack of room to move; on release the cursor goes back where it was.</p>
<h3>Number fields</h3>
<ul>
<li><b>Hold and drag up or down</b>: changes the value (one step every 2 pixels). At the edge of the window the cursor jumps to the other side, so you can keep dragging.</li>
<li><b>Click (without dragging)</b>: type a number, Enter to confirm, Esc to cancel.</li>
<li>While dragging, hold <b>Shift</b> for steps a tenth the size (fine), <b>Ctrl</b> for ten times (coarse), or <b>Alt</b> to go past the slider's suggested range (typed numbers too).</li>
<li>The wheel does not change number fields, so scrolling a panel never changes a value by accident.</li>
<li>The ◆ beside a field is for keyframes (see "[[guide:keyframes|Keyframes]]").</li>
</ul>
<h3>What Ctrl, Shift and Alt do</h3>
<p>They may be pressed in the middle of a drag: everything is worked out from how it was before the drag, and letting go gives back what it is without the key.</p>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Hold</th><th>While dragging or scaling</th><th>While clicking</th></tr>
<tr><td>Ctrl</td><td>No snapping for now (the other way round in the node editor: Ctrl switches grid snapping for the moment)</td><td>Add to / remove from the selection</td></tr>
<tr><td>Shift</td><td>Moves only across or only up and down; keeps proportions when scaling; rotates in steps of 15°; fine steps in number fields</td><td>Add to / remove from the selection</td></tr>
<tr><td>Alt</td><td>Dragging a clip duplicates it; scaling is about the center</td><td>—</td></tr>
</table>
<h3>Common shortcuts</h3>
<p>Each command in the menus shows its key; all of them are listed in [[keys|All shortcuts]]. When and why to use a key is told on the page that uses it; the editing keys are in [[guide:editing|Timeline basics]]. Every key can be changed: see [[guide:settings|Settings]].</p>
<p>Space (play / pause), {{key:file.save|Ctrl+S}}, {{key:edit.undo|Ctrl+Z}} / {{key:edit.redo|Ctrl+Y}} ({{key:edit.redo|Ctrl+Shift+Z}}), {{key:play.fullscreen|F}} (fullscreen preview) and {{key:help.wiki|F1}} work everywhere in the program, including floating panels and the fullscreen preview. Only when the text being typed in a field has an undo of its own does {{key:edit.undo|Ctrl+Z}} go to that field first.</p>"""),

    "guide:settings": ("Settings", """<h1>Settings</h1>
<p>File ▸ Settings… ({{key:file.settings|Ctrl+,}}) fits KiaseCut to your own habits. This page goes through the settings most often changed, tab by tab, then shortcuts, theme, graphics card and glide.</p>
<h3>General</h3>
<ul>
<li><b>[[set:general/language|Language]]</b>: Chinese or English, after a restart.</li>
<li><b>[[set:general/ui_scale|Interface scale]]</b>: the whole interface (text, buttons, spacing) bigger or smaller, for high-resolution screens or text that is too small; after a restart.</li>
<li><b>[[set:general/splash_extra|Linger on the splash screen]]</b>: keeps the start-up animation on a few seconds longer. The glide settings are on this page too (see Glide below).</li>
<li><b>[[set:general/habit_start|On start]]</b>: open the Project Manager (the default), or the last project straight away (the Project Manager when it cannot be found).</li>
<li><b>[[set:general/habit_time_format|Time format]]</b>: the playhead time, lengths, a clip's start in Properties and so on read as min:sec.frame (the default), hr:min:sec:frame, seconds or frames; the timeline ruler stays as it is, and a BPM timebase still shows bars.beats.parts.</li>
</ul>
<h3>Folders and storage</h3>
<ul>
<li><b>[[set:folders/root|Root folder]]</b>: where KiaseCut keeps the Library, projects and auto-saves. The shortcuts, mouse buttons, themes, layouts, LFOs, curves and color cards you saved are all in its preset folder: that one is enough to back up (what used to be in tools is copied there, and left where it was).</li>
<li><b>[[set:folders/library|Library location]]</b>: can be on another disk or a cloud-synced folder; when changing it, tick Copy the current Library's content to the new location (files of the same name already there are listed first and left as they are: move them away yourself to have them replaced. The files in the old location all stay); Restore the default location goes back.</li>
<li><b>[[set:folders/projects|Default location of new projects]]</b>, <b>[[set:folders/autosave|Auto-save interval]]</b> ({{setting:autosave_min|every 5 minutes}}), <b>[[set:folders/autosave_limit|Auto-save limit]]</b> ({{setting:autosave_limit|30}}), <b>[[set:folders/autosave_dir|Auto-save location]]</b>, <b>[[set:folders/cache_mode|Cache location]]</b> (proxies, waveforms, drawn pictures; move it to a bigger disk when space runs short), <b>[[set:folders/cache_limit|Cache size limit]]</b> (10 GB by default: over it, the least recently used decoded sound and proxy files are deleted and made again when needed).</li>
</ul>
<h3>Project, editing, habits, questions</h3>
<ul>
<li><b>[[set:project|Project and export]]</b>: the resolution and frame rate of new projects, the default export folder.</li>
<li><b>[[set:edit/snap_default|Edit]]</b>: whether snapping and Follow playhead are on when the program starts; how long a new picture (also shapes, paths and static clips; 5 seconds by default) and a new text (3 seconds) are; [[set:edit/habit_undo_limit|Undo steps kept]] (200 by default; each step keeps a copy of the whole project, so many take a lot of memory).</li>
<li><b>[[set:habits/zoom_anchor|Habits]]</b>: whether the timeline's Ctrl+wheel zoom centres on the mouse pointer (the default), on the playhead or on a fixed place of the track area (0% is its left edge, so the start of the video stays put); try it on the small timeline below it. The same page also has: a scroll bar under the tracks, whether Delete leaves a gap or lets later clips close it (Shift+Delete does the other), whether a clip added from a list goes at the playhead or at the end of the track, whether a click on empty track space moves the playhead, whether the playhead stays or moves to the end of a newly added clip, and [[set:habits/habit_drag_px|how many pixels a number drag moves per step]] (2 by default, node fields too), and [[set:habits/habit_trail_s|how many seconds of the motion path are drawn each side of the playhead]] (3 by default).</li>
<li><b>[[set:questions|Questions]]</b>: every question you ticked Don't ask again on is listed here, to turn back on one by one, or all at once with Reset all "Don't ask again".</li>
<li>Reminders on <b>[[set:questions|Questions]]</b>: a notice you ticked Don't remind me again on (such as where to see a download in the background) is turned back on here.</li>
<li><b>[[set:downloads|Downloads]]</b>: what is downloaded only when first used (the auto subtitles' models): download, see the progress, cancel, delete what is downloaded; Open folder opens where the models are.</li>
</ul>
<h3>Shortcuts</h3>
<p>Every shortcut can be changed: [[set:shortcuts|Settings ▸ Shortcuts]] ({{key:file.settings|Ctrl+,}} opens Settings), modelled on Premiere's Keyboard Shortcuts window. The list shows every command by group (the menus', and the keys of the preview, the timeline and the node editor), and can be searched by command name or by key. Pick a command, press "Add shortcut" and then the combination you want; a command can have several keys, "Remove" takes one away and "Reset to default" goes back to the default keys. If the key is already another command's in the same place you are asked whether to reassign it (the old command then loses it). Besides "Default" there are built-in sets with the keys of other editors: Premiere Pro, Kdenlive, Shotcut, DaVinci Resolve, CapCut / JianYing and Final Cut Pro (Ctrl for Cmd); what the other program has no counterpart of keeps KiaseCut's key. The built-in sets cannot be changed: the first change asks which set of your own to save it in, and takes the keys of the set you were using along. Sets can be saved as, duplicated, renamed and deleted, and exported to a file or imported from one (commands the file has that this program does not know are skipped). OK applies them at once, and the menus show the new keys. Esc / Enter while dragging, X / Y and typed numbers during a grab (G), and mouse actions with a modifier are not changed here (the mouse's are in [[set:mouse|Mouse]]).</p>
<h3>Mouse</h3>
<p>What the mouse buttons do with keys held can be changed too: [[set:mouse|Settings ▸ Mouse]]. A mouse is drawn on the left: click a button (or its name beside it, or just press that button on the drawing) to list only its bindings, or "Everywhere" for all of them; the numbers say how many rows each button has. Each row is an <b>area</b> (everywhere, the timeline, the preview, the 3D view, the node editor, the sound node editor, the curve editor, the keyframe panel, panels and lists, value fields), the <b>keys held</b> (Ctrl / Shift / Alt / Meta: the key caps pressed in are the ones to hold), the <b>gesture</b> (drag, click, double-click, turn of the wheel) and what it <b>does</b>:</p>
<ul>
<li>The view's own actions: pan the view, zoom, scroll, scroll sideways, zoom vertically (the timeline's track height, the curves' value range), 3D orbit, move the backdrop (node editor), change the value (value fields).</li>
<li><b>Act as another button</b>: for example "Everywhere: side button 1 drag → as the middle button" makes side button 1 the middle button in the whole program, so holding it and turning the wheel works as with the middle button held (what mouse software does on Windows, on Linux too).</li>
<li><b>Run a shortcut command</b>: any command of the [[set:shortcuts|shortcuts]], for example "side button 2 click → Undo".</li>
<li><b>Nothing</b>: the press does nothing at all.</li>
</ul>
<p>An area's row beats an "Everywhere" one; with more keys held than any row has, the closest row is used (with no Ctrl+Alt+wheel, Alt+wheel; the higher row in the table first). Only value fields want exactly the keys of a row. Two rows for the same area, button, keys and gesture get a red mark. "Press here to test" at the bottom: choose an area, then press a button there (keys held too), click, double-click or turn the wheel, and it says which row fires.</p>
<p>The set in use is chosen at the top: <b>KiaseCut default</b> (exactly as before), <b>Lunacy / Figma</b> (preview and node editors: the wheel scrolls, Shift+wheel sideways, Ctrl+wheel zooms, middle drag pans; Space+drag stays), <b>Blender</b> (the wheel zooms, Ctrl+wheel sideways, Shift+wheel up and down, middle drag pans, in the 3D view it orbits and Shift+middle pans, Ctrl+middle drag zooms) and <b>Premiere / Resolve</b> (timeline: the wheel scrolls along time, Alt+wheel zooms, Ctrl or Shift+wheel scrolls the tracks); what those programs have no counterpart of stays KiaseCut's. A built-in set cannot be changed: the first change asks for the name of a set of your own. "⋯" has Save as, Duplicate, Rename, Delete, Import and Export; "Back to the default" goes back to KiaseCut default. OK applies it at once. The Habits page's "node editor wheel" and "changing values with the wheel" moved here (if you had changed them, a set "My mouse bindings" is made for you that works as before).</p>
<h3>Theme</h3>
<p>The colours of the whole program can be changed too: [[set:theme|Settings ▸ Theme]]. The list shows every colour by area (backgrounds, text, accent and status, timeline, node editor, preview); pick one and press "Pick a colour…" (alpha is allowed), and the whole program changes at once; Cancel puts everything back. "Reset to default" puts the colour back to its default value, and the accent also has "Use the system's". The built-in "Default" cannot be changed: the first change asks for the name of a theme of your own to make from it. Themes can be saved as new ones, duplicated, renamed and deleted, and exported to a file or imported from one (colours it does not know are skipped; a malformed file is refused with the reason). The colours of clips and tracks, the data-type colours of nodes, the meter and the waveforms carry meaning and are not part of a theme.</p>
<h3>Graphics card</h3>
<p>To see whether the graphics card is used: [[set:system/gpu_used|Settings ▸ System]] lists, under "In use", the card the preview and the filters and export really draw on (the OpenGL name, vendor and version; shown once the preview has drawn, or after pressing Test), and the hardware encoders ffmpeg offers (NVENC, QSV, VAAPI, AMF). A name like llvmpipe or Microsoft Basic Render Driver means the CPU draws, and an orange warning appears (common reasons: no graphics driver, a remote desktop, a virtual machine). On a laptop with two cards, Windows often gives programs it has no setting for the built-in card; use the "Graphics card" list on the same page: on Linux choose, press OK and open the program again (it uses the PRIME environment variables; variables you set yourself win); on Windows choose, press "Apply to Windows" - this writes the Graphics settings preference of this program (python.exe or kiasecut.exe) - and open the program again (or add it yourself in Windows Settings ▸ System ▸ Display ▸ Graphics). "Auto" changes nothing at all.</p>
<h3>Glide</h3>
<p>After scrolling or zooming with the wheel, or letting go of a middle-drag, the view does not stop dead but <b>glides a little further</b> (a touchpad already follows your fingers, so nothing is added there). How long it glides can be changed in [[set:general/inertia_mode|File ▸ Settings, under "Glide settings"]] ({{key:file.settings|Ctrl+,}}).</p>
<ul>
<li>The value is a percentage: <b>100%</b> is the default{{setting:inertia_all}} (one wheel notch settles in about 0.2 s); <b>0%</b> is no glide and everything arrives at once; larger glides longer (up to 400%).</li>
<li>"Global" sets one value for everything; "Separate" lets you set each on its own: general scrolling (panels, lists), timeline scrolling, timeline zoom (the Keyframes panel's time follows these two as well), preview zoom, node editor zoom and releasing a middle-drag.</li>
<li>If zooming or scrolling feels floaty, turn it down; for Blender's crisp notch-by-notch feel, set 0%.</li>
</ul>"""),

    "guide:editing": ("Timeline basics", """<h1>Timeline basics</h1>
<h3>Putting media on it</h3>
<ul>
<li>Drag a file from the Media panel onto the timeline, or double-click it to add it at the playhead.</li>
<li>Drag a clip to move it (also to another track of the same kind); drag a clip's edge to trim it.</li>
<li>With snapping ({{key:play.snap|N}}) on, moving and trimming line up with the playhead, other clips' starts and ends, and keyframes; a yellow line means they are aligned.</li>
<li>{{key:edit.split|Ctrl+B}} splits the selected clips at the playhead (with none selected, every clip under the playhead); {{key:edit.delete|Delete}} deletes.</li>
</ul>
<h3>Common keys</h3>
<p>The keys used most while editing, and when to use them. Every key is in the menus too, and all of them are in [[keys|All shortcuts]]. {{key:play.hide_track|H}}, {{key:play.lock_track|Alt+L}}, {{key:play.reference|R}}, and {{key:play.marker|M}} with tracks chosen, work on the chosen tracks: click the track's name first (or select clips on that track).</p>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Key</th><th>What it does</th><th>When to use it</th></tr>
<tr><td>{{key:play.toggle|Space}}</td><td>Play / pause</td><td>Any time</td></tr>
<tr><td>{{key:play.back|←}} / {{key:play.forward|→}}, {{key:play.back_second|Shift+←}} / {{key:play.forward_second|→|Shift+Right}}</td><td>Back or on by one frame / one second</td><td>Finding the frame to cut at: a second at a time first, then frame by frame</td></tr>
<tr><td>{{key:play.start|Home}} / {{key:play.end|End}}</td><td>Go to the start / end</td><td>Watching from the start</td></tr>
<tr><td>{{key:play.prev_edit|↑}} / {{key:play.next_edit|↓}}</td><td>Previous / next edit point (where clips start and end)</td><td>Putting the playhead on a clip's edge, to add or cut there</td></tr>
<tr><td>{{key:play.slower|J}} / {{key:play.pause|K}} / {{key:play.faster|L}}</td><td>Slow the preview down / pause / speed it up (0.25 × to 4 ×)</td><td>Skimming long footage; {{key:play.slower|J}} does not play backwards</td></tr>
<tr><td>{{key:edit.split|Ctrl+B}}</td><td>Split at the playhead</td><td>Cutting one clip into two</td></tr>
<tr><td>{{key:edit.trim_left_ripple|Q}} / {{key:edit.trim_right_ripple|W}}, {{key:edit.trim_left|Shift+Q}} / {{key:edit.trim_right|W|Shift+W}}</td><td>Remove the part before / after the playhead</td><td>See [[guide:start_cut|Cutting: split, delete, ripple trim]]</td></tr>
<tr><td>{{key:edit.delete|Delete}} (or {{key:edit.delete|X}}), {{key:edit.ripple_delete|Shift+Delete}}</td><td>Delete; ripple delete (the clips after close the gap)</td><td>A whole clip is not wanted</td></tr>
<tr><td>{{key:edit.copy|Ctrl+C}} / {{key:edit.cut|Ctrl+X}} / {{key:edit.paste|Ctrl+V}}</td><td>Copy, cut, paste; pasted clips start at the playhead, back on their own tracks where they fit</td><td>Moving clips far away, or to another timeline</td></tr>
<tr><td>{{key:edit.duplicate|Shift+D}} (or {{key:edit.duplicate|Alt+D}}, {{key:edit.duplicate|Ctrl+Shift+C}})</td><td>Duplicate, placed after the original</td><td>Using the same clip again (subtitles, titles)</td></tr>
<tr><td>{{key:edit.rows_up|Ctrl+↑}} / {{key:edit.rows_down|Ctrl+↓}}</td><td>Move the selected clips to the track above / below</td><td>Changing what covers what</td></tr>
<tr><td>{{key:timeline.grab|G}}</td><td>Grab: the selected clips follow the pointer; a click or Enter puts them down, Esc or the right button puts them back</td><td>Moving without holding the mouse button</td></tr>
<tr><td>{{key:edit.select_all|Ctrl+A}} / {{key:edit.deselect|Ctrl+D}}</td><td>Select all / deselect (with nothing selected: clear the in and out points)</td><td>Moving everything at once</td></tr>
<tr><td>{{key:edit.rename|F2}}</td><td>Rename</td><td>Finding clips once there are many</td></tr>
<tr><td>{{key:play.mark_in|I}} / {{key:play.mark_out|O}}, {{key:play.clear_marks|Alt+X}}</td><td>Mark the in point, the out point; clear them</td><td>Watching, playing or exporting only one part (right-dragging on the timeline works too)</td></tr>
<tr><td>{{key:play.mark_range|Ctrl+Alt+P}}</td><td>Play from the in to the out point</td><td>Checking a short part again and again</td></tr>
<tr><td>{{key:play.marker|M}}</td><td>Put a marker at the playhead (with tracks chosen: mute them)</td><td>Noting a place to come back to, or the beats of the music</td></tr>
<tr><td>{{key:play.hide_track|H}}</td><td>Hide / show the chosen tracks</td><td>Seeing the layer underneath for a moment</td></tr>
<tr><td>{{key:play.lock_track|Alt+L}}</td><td>Lock / unlock the chosen tracks</td><td>Keeping finished tracks safe from accidental changes</td></tr>
<tr><td>{{key:play.reference|R}}</td><td>Make / stop being a reference track: seen and heard only while editing, never exported</td><td>Original footage or music to compare with</td></tr>
<tr><td>{{key:play.snap|N}}</td><td>Snapping on / off</td><td>Turn it off to place things between snap points (or hold Ctrl while dragging)</td></tr>
<tr><td>{{key:play.zoom_in|Ctrl+=}} / Ctrl+−, {{key:play.zoom_fit|Shift+Z}} (or {{key:play.zoom_all|Ctrl+0}})</td><td>Zoom time in / out; zoom to the whole project</td><td>Zoom in for details, out to find things</td></tr>
<tr><td>Tab / Esc</td><td>Go into the selected compound (a group: open or fold it) / go back up</td><td>Changing what is inside a compound</td></tr>
<tr><td>{{key:window.close_tab|Ctrl+W}}</td><td>Close the current timeline tab</td><td>Too many tabs open</td></tr>
<tr><td>{{key:play.fullscreen|F}}</td><td>Full-screen preview</td><td>Watching the result from start to end</td></tr>
</table>
<p>While the Follow playhead button above the timeline (also in the Playback menu) is on, the timeline keeps scrolling during playback, with the playhead about a third of the way in from the left; dragging or scrolling the timeline while playing turns it off.</p>
<h3>Selecting and viewing</h3>
<ul>
<li>Ctrl or Shift+click adds to or removes from the selection; drag a box from empty space to select every clip in it.</li>
<li>The wheel scrolls up and down, Shift+wheel sideways, and Ctrl+wheel zooms time; hold the middle button and drag to move the view, as in Blender.</li>
<li>In the preview, click a clip to select it and drag to move it; drag the squares at the corners and sides to scale, and the dot above to rotate. Moving snaps to the middle of the frame and to other clips; hold Ctrl to stop snapping for now, or Alt to drag out a copy.</li>
</ul>
<h3>Tracks and timelines</h3>
<ul>
<li>There are only two kinds of track: picture (V1, V2 and so on, from the bottom up) and sound (A1, A2 and so on). Video, picture, text, shape and filter clips all go on picture tracks and can be stacked on any of them. Drag the line under a track's name to change its height; Alt+wheel changes them all at once.</li>
<li>If you drag a clip onto a place that is taken, it stays at the time you put it and a new track opens beside that one (above for pictures, below for sound); while you drag, a white line shows where the new track will open.</li>
<li>A clip's start and end always fall on the project's frames (dragging, cutting and placing at the playhead alike), so exports do not drift.</li>
<li>A project can have several timelines; switch with the tabs above the timeline. "+" adds one, double-clicking renames it, and right-clicking duplicates or deletes it.</li>
<li>Right-click a clip or track to rename it or give it a color. Clips are colored by type by default.</li>
</ul>
<h3>Time selections and markers</h3>
<ul>
<li>Right-drag on the timeline to select a stretch of time: playback starts there and loops inside it, and you can export just that stretch. {{key:play.clear_marks|Alt+X}} clears it; with no clips selected, {{key:edit.deselect|Ctrl+D}} clears it too.</li>
<li>{{key:play.marker|M}} puts a marker at the playhead; click it to jump there, drag to move it, double-click to rename it.</li>
<li>"Precision" sets how many steps a second has while editing (the playhead, {{key:play.back|←}} {{key:play.forward|→}} and keyframes follow it); by default it follows the project's frame rate. When it is finer than the project, the playhead and keyframes can sit between two frames, while clips still start and end on the project's frames.</li>
<li>With the time base set to BPM (see [[guide:beats|Beat alignment]]), the ruler shows bars and beats, and dragging and the playhead snap to the beat lines (like FL's grid), more finely the further you zoom in; hold Ctrl to stop snapping for now.</li>
</ul>"""),

    "guide:project": ("Projects and media", """<h1>Projects and media</h1>
<h3>Project manager</h3>
<p>When KiaseCut starts without a project, you see the <b>project manager</b> first: each project is a card, with the most recently saved first. File ▸ Project manager ({{key:file.project_manager|Ctrl+Shift+O}}) opens it too.</p>
<ul>
<li>It has a search field at the top; projects can go into folders (double-click a folder card to go in, click the path above or the folder tree on the left to come back), and "Add" at the bottom left makes a new project or folder.</li>
<li>The "Auto-saves" folder card holds the backups the program saves by itself; the program's other own folders are not shown here. "Close current project" and "Settings…" are in the ⋯ at the top right.</li>
<li>Right-click a card to rename it, duplicate it, move it to another folder (or just drag it onto a folder card), delete it (to the Recycle Bin) or show its folder.</li>
<li>Double-click a card to open the project; "Open another project…" opens one that is not in the list.</li>
<li>Project thumbnail: File ▸ Use this frame as project thumbnail saves the frame the preview is showing.</li>
</ul>
<h3>Saving and exporting</h3>
<p>{{key:file.save|Ctrl+S}} saves and {{key:file.export|Ctrl+E}} exports a video. A project is saved in its own project folder.</p>
<ul>
<li>{{key:file.new|Ctrl+N}} makes a new project, {{key:file.open|Ctrl+O}} opens a project file (one missing from the project manager's list too).</li>
<li>{{key:file.save_as|Ctrl+Shift+S}} saves as: keeps it as another project, to try a new cut on a copy without touching the original, for example.</li>
<li>{{key:file.info|F11}} shows the project info: title, author, comments, and when the project was started, how long it has been edited and how many times it was opened.</li>
</ul>
<h3>Media</h3>
<ul>
<li>The Media panel on the left (This project) holds imported files ({{key:file.import_media|Ctrl+Shift+I}} imports); organize them with folders and move them by dragging.</li>
<li>Drag media onto the timeline, or double-click it, to add it at the playhead.</li>
<li>SVG pictures are used like any picture; they are drawn again at the size shown, so they stay sharp when enlarged.</li>
<li>Videos filmed upright, and JPEG and TIFF photos taken upright, are turned the way the file says. What a PNG or WebP says of its orientation is not read: it is shown as it is stored; if it lies on its side, turn it with "Rotation".</li>
</ul>
<h3>Basic objects</h3>
<p>The Basic objects panel (Built-in) has solid colors, gradients and basic shapes (rectangle, circle, triangle, star, heart, arrow and so on), as well as text styles, Audio Visualizers and particles (sparks, confetti / streamers, floating bokeh), with no files to import. Of the two colors at the top of the panel, the first is the fill and the second the outline.
Drag one onto the timeline or double-click to add it. With it selected, "Object settings" in Properties changes its size, color, corner radius, outline and so on, all of which can be keyframed.</p>
<h3>Dashed outlines</h3>
<p>The outline of shapes and pen paths and the outline of text both have a line style: solid, dashed, dotted or dash-dot. Dashes have a length, a gap,
an offset and ends (round or flat); a dot is as large as the outline is wide. A closed outline takes a whole number of repeats, so it shows no seam. Keyframe the offset and the dashes flow along the edge.</p>
<h3>Replacing media</h3>
<p>Hold Alt and drag other media onto a clip on the timeline: the clip lights up with "Replace media", and letting go swaps in the new media. Position, length, transform, masks, effects and keyframes are all kept. With several clips selected, dropping onto one of them replaces them all.</p>"""),

    "guide:library": ("My Library and font replacement", """<h1>My Library and font replacement</h1>
<p>What every project may use is kept in the Library; fonts missing on another computer or system are made up for with font replacement.</p>
<h3>My Library</h3>
<p>The Library is a folder for things <b>every project can use</b>: videos, pictures, sound effects, text styles, your own filters, effect presets, sound effect presets and compounds. They are shown in the matching panels; press "My Library" on a panel (Media, Basic objects, VFX, Compound; sound effect presets are in Media) to see them. Above are the Library's location and "Settings…".</p>
<p>Sound effect presets are the soundpresets folder of the Library: sort them into folders, rename them, put .kcsfx files in it or give them to others. The ones that used to be hidden inside presets are copied there the first time the Library is opened, and left where they were.</p>
<h3>Font replacement</h3>
<p>Text uses font files. When a project moves between Windows and Linux, the other system may not have a font, so opening the project shows a window where you choose a replacement for each missing one (the program suggests one first). You can open it again later from Edit ▸ Font replacement….</p>
<h3>Color palette</h3>
<p>Tools ▸ Color palette: keep the colours you use as cards, each with a name, a note and its colours (the eyedropper picks them off the screen). The colour picker shows the cards too, so a series of videos keeps its colours. Cards can be exported as text and imported, to share them.</p>"""),

    "guide:preview": ("Preview and properties", """<h1>Preview and properties</h1>
<p>The preview shows the result of the current frame and is the most direct place to arrange clips. The Properties panel lists every value of the selected clip.</p>
<h3>Working directly in the preview</h3>
<ul>
<li>Click a clip to select it; drag to move it. While moving, it snaps to the frame's center lines and edges, other clips' centers and edges, and equal spacing (pink marks). Hold Ctrl to stop snapping for now, Shift to move only across or only up and down.</li>
<li>Drag a square at a corner or side to scale, with the opposite corner or side staying put; hold Alt to scale about the center, Ctrl to stop snapping. With width and height linked, corners keep the proportions; unlinked, corners move freely (Shift keeps the proportions) and sides change only their own direction.</li>
<li>Drag the dot above to rotate; it holds near right angles. Hold Shift for steps of 15°.</li>
<li>Dragging with Alt <b>duplicates</b>: the original stays and the copy goes where you let go.</li>
<li>Shift or Ctrl+click adds to or removes from the selection; drag a box from empty space to select what it touches; several selected clips move together.</li>
<li>For clips arranged in a row, column or grid, pink bars appear when you point at them; drag one to make all the gaps equal.</li>
<li>When a selected clip moves (keyframes, an LFO, a followed path, a parent...), the preview draws its motion path round the playhead: a tick at every frame, so the wider apart the faster, and a dot at every position keyframe. It is updated while the clip is dragged, but only on release when keyframes are recorded during playback or a keyframed global parameter is dragged. In a 3D scene with a camera it is not drawn: a level with a camera object anywhere in it counts as one. How many seconds are drawn is in [[set:habits/habit_trail_s|Settings ▸ Habits]].</li>
<li>With the mouse over the preview, the arrow keys move the selected clips 1 pixel (Shift+arrow keys 10); {{key:preview.flip_h|Shift+H}} / {{key:preview.flip_v|Shift+V}} flip left to right and top to bottom.</li>
<li>For a closer look: the wheel zooms the preview around the pointer and a middle-drag moves the picture; {{key:preview.box_zoom|Shift+B}} then dragging a box zooms to that box (Esc cancels); {{key:preview.fit|Home}} fits the whole picture again. While zoomed in, the top left corner shows the percentage. This only changes how big you see it, not the clips.</li>
<li>{{key:preview.randomize|Alt+Shift+R}} opens the Random transform window: the selected clips are moved, turned and changed at random, within ranges and from a seed you set (with several clips, Force spacing can be ticked too), with the result shown as you adjust. For scattering a pile of clips.</li>
<li>Pictures, videos and compounds have a dot inside each corner; drag it inwards to round the corners (Shift: all four together). Double-click a dot to type that corner's value (Shift+double-click for all four).</li>
<li>Right-clicking the preview gives common actions: convert to path, edit path, path operations, flip, and rulers and grid lines on and off.</li>
<li>To adjust a mask in the preview, press "Edit mask" in the Mask panel (or {{key:edit.mask_edit|Shift+M}}). While it is on, dragging moves the mask, its squares scale it, the dot rotates it and the arrow changes the feather, and the clip itself does not move. Press it again, select another clip or close the Mask panel to return to normal dragging. With the panel open but the button off, dragging still moves the clip.</li>
<li>The preview, timeline and node editor take the keyboard focus as soon as the mouse is over them; no click needed. While you are typing in a field (words or numbers) the focus stays in it wherever the mouse goes, until you press Esc or click outside the field.</li>
<li>Double-click a text on the preview to type right in the picture: the caret, the selection and what the input method is still composing are drawn with the words, so its effects are on them too. Click and drag to select (double-click picks a word, right-click has cut / copy / paste); ↑↓, Home and End follow the lines as drawn; Esc, Ctrl+Enter or a click elsewhere finishes. Typing in <b>Content</b> in the properties shows in the preview at once too. The text grows as its <b>Align</b> says: left keeps its left edge and grows rightwards, right keeps its right edge and grows leftwards, centre grows both ways (the position is adjusted, the anchor is not touched; nothing moves if the position has keyframes or the text has a fixed width). While you type words in a field CapsLock is only for capitals: it does not lock the preview. (A text turned into a 3D solid still uses a box laid over it.)</li>
<li>For rulers, guides, grid lines and Alt measuring see "[[guide:design|Rulers, alignment and design tools]]"; for drawing paths see "[[guide:pen|The pen and paths]]".</li>
</ul>
<h3>The Properties panel</h3>
<ul>
<li>Shows the selected clip's values: position, scale, rotation, opacity, blend mode and so on. A row of small tabs at the top sorts them: Parameter (what is specific to that kind of clip: text, object settings, component parameters, filter strength, camera, light, group…), Transform (position, scale, rotation, anchor, parent, follow path), Look (opacity, blend mode, corner radius, shadow, a text's fill and outline, 3D solid), Time (speed, freeze frame) and Sound (volume, normalize). Only the categories the clip has appear, and with just one the row is hidden. Each kind of clip remembers the page it was on. The ◆ beside each is for keyframes (see "[[guide:keyframes|Keyframes]]").</li>
<li>With several clips selected, values they share are shown and differing ones show "--". Change a value and all the selected clips are set to it (one undo step).</li>
<li>Type into a number field, or hold and drag on it; at the edge of the screen the cursor jumps to the other side and you carry on.</li>
</ul>
<h3>Alignment and even spacing</h3>
<p>At the top of Properties' Transform tab are six alignment buttons: left, center, right, top, middle and bottom. With several clips selected they align to each other within the box around them; with one it aligns to the canvas.
With two or more selected, "Space evenly" makes the gaps between neighboring clips equal. The "Spacing" field shows the current gap; type a number to set every gap to it (a negative number means overlap).</p>"""),

    "guide:design": ("Rulers, alignment and design tools", """<h1>Rulers, alignment and design tools</h1>
<p>The layout tools of design programs such as Figma and Illustrator are all on the preview. The View menu has their switches, and so does right-clicking the preview.</p>
<h3>Rulers and guides</h3>
<ul>
<li>View ▸ Rulers ({{key:view.rulers|Ctrl+R}}): rulers appear along the top and left of the preview, measured in canvas pixels, and the canvas makes room for them.</li>
<li>Drag <b>down from the top ruler</b> to pull out a horizontal guide, and <b>right from the left ruler</b> for a vertical one; the position shows beside it while you drag. It snaps to the canvas's center and edges and to the grid lines (hold Ctrl for no snapping).</li>
<li>A guide in empty space can be dragged to move it; <b>drag it back onto a ruler</b> to delete it. View ▸ Clear all guides removes them all. Guides are saved with the project (inside a compound, with that compound).</li>
<li>Moving and scaling clips, dragging in media and dragging pen points snap to the guides (View ▸ Snap to guides turns this off).</li>
</ul>
<h3>Grid lines</h3>
<p>View ▸ Grid lines ({{key:view.grid|Ctrl+'}}) shows the grid, and "Grid spacing…" sets the size of its cells (canvas pixels). "Snap to grid lines" ({{key:view.snap_grid|Ctrl+Shift+'}}) makes the sides and centers of clips, guides and pen points all snap to it.</p>
<h3>Alt measuring</h3>
<p>With a clip selected, <b>hold Alt</b> and move the mouse over another clip (empty space means the canvas): red lines mark the distances between the two in pixels, the gap between them when apart, or the distances on all four sides when one is inside the other.</p>
<h3>Nudging with the arrow keys</h3>
<p>With the mouse over the preview, the arrow keys move the selected clips 1 pixel, and Shift+arrow keys 10.</p>
<h3>The 9 anchor points</h3>
<p>"Anchor point" in Properties has nine buttons. Press one and the anchor moves to that corner, side or the center of the clip. <b>The clip itself does not move</b>; position X / Y change to the coordinates of that point (like Photoshop's reference point). The center of rotation and scaling is a different point, which you drag in the preview.</p>
<h3>Flipping and rounded corners</h3>
<ul>
<li>"Flip" in Properties has two buttons, horizontal and vertical ({{key:preview.flip_h|Shift+H}} and {{key:preview.flip_v|Shift+V}} on the preview). It flips the picture; the position stays.</li>
<li>Pictures, videos and compounds have a dot inside each corner; drag it inwards to round that corner, or double-click it to type its value. Properties also has a value for each of the four corners.</li>
</ul>
<h3>Aligning and equal spacing</h3>
<p>For the alignment buttons, "Space evenly" and dragging the pink bars, see "[[guide:preview|Preview and properties]]".</p>"""),

    "guide:pen": ("The pen and paths", """<h1>The pen and paths</h1>
<p>The pen tool draws Bézier paths, and what you draw is a "path" clip: like the built-in shapes it has a fill, outline and colors, and can be moved, scaled, rotated, keyframed and given effects.</p>
<h3>Drawing a path</h3>
<ol>
<li>With the mouse over the preview press <b>{{key:preview.pen|P}}</b>, or press the pen button above the preview.</li>
<li><b>Click</b> to put down a corner point; <b>hold and drag</b> for a smooth point, where the direction and length of the drag make the handles (hold Alt to pull out one side's handle only). Hold Shift to keep a point on a 45° direction from the last one.</li>
<li>Click the first point to <b>close</b> the path (a filled shape); press Enter, double-click or right-click to end an <b>open</b> path (a line). Backspace takes back a point and Esc gives up.</li>
</ol>
<p>The finished path becomes a new clip at the playhead, placed where you drew it.</p>
<h3>Editing points</h3>
<p>Double-click a path clip (or select it and press Enter, or right-click ▸ Edit path):</p>
<ul>
<li>Click to select a point, Shift+click to add or remove, drag a box from empty space, or {{key:edit.select_all|Ctrl+A}} for all. Dragging a selected point moves them all together, the arrow keys move them 1 / 10 pixels and Delete removes them.</li>
<li>Drag handles to change the curve; the two handles of a smooth point stay in line, and holding Alt moves one side on its own.</li>
<li>Click a segment to add a point; Alt+click or double-click a point to switch it between corner and smooth (while drawing, you can double-click a point you have placed; double-clicking empty space ends the path).</li>
<li><b>Ctrl+click an end of an open path</b> (ends are shown as diamonds) to carry on drawing from it. While drawing, clicking the starting point closes the path, and clicking an end of another open path joins the two.</li>
<li><b>Shift+click empty space</b> to add another path to the same clip; where paths overlap there are holes.</li>
<li>Enter or Esc finishes; clicking another clip also finishes and selects that clip. Every action is one undo step.</li>
</ul>
<h3>The point type bar</h3>
<p>While the pen tool is on there is a row of buttons above the preview. The lit one is what the selected points (while drawing: the last one) are now; click another to change them, or press <b>1</b>–<b>4</b> (not on the numeric keypad, which moves the view):</p>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Key</th><th>Type</th><th>Meaning</th></tr>
<tr><td>1</td><td>Straight</td><td>No handles: straight on both sides</td></tr>
<tr><td>2</td><td>Mirrored</td><td>The two handles in a straight line and as long as each other: drag one and the other changes with it</td></tr>
<tr><td>3</td><td>Asymmetric</td><td>The two handles in a straight line, each its own length: drag one and the other only turns with it</td></tr>
<tr><td>4</td><td>Disconnected</td><td>Each handle on its own, for a sharp point. Coming from a straight point, the handles lie on the straight lines until you drag them</td></tr>
</table>
<p>With points of different types selected, none is lit. The button at the far right is lit when the path is <b>closed</b>; press it again to open it.</p>
<h3>Path operations</h3>
<p>Select two or more shapes or paths and use Edit ▸ Path operations (or right-click) to <b>union, subtract, intersect or exclude</b> them; you get a new path clip that replaces the originals (one undo step). The lowest one is the base: subtracting takes the ones above away from it. With curved shapes such as circles and stars, the result becomes many short straight segments.</p>
<h3>Convert to path</h3>
<p>Right-click ▸ Convert to path: shapes and text become path clips (text becomes the outlines of its letters and can no longer be retyped). Timing, mask, effects, blend mode and opacity carry over.</p>
<h3>Expand SVG</h3>
<p>Right-click an SVG picture ▸ Expand SVG: it becomes a group in the same place, looking the same, with every shape a path clip whose points and colors can be edited. The SVG's own groups are kept. Timing, position, keyframes, mask and effects stay on the group.
Parts that cannot be shapes, such as text, photos and filters, each stay an SVG picture in their place (the status bar says how many). Line ends (flat, round, square) are kept too; only lines that were stretched one way become filled outlines, so their width can no longer be changed as a number.</p>
<h3>Line ends</h3>
<p>The two ends of an open path can be <b>flat</b> (stopping exactly at the end point), <b>round</b> or <b>square</b> (reaching half the line's width further): choose "Line ends" with the outline settings in Properties. An end with an arrow mark shows the mark instead; for dashed lines, "Dash ends" is used.</p>
<h3>Path masks</h3>
<p>A clip's own mask can also be a pen path: press "Edit mask" in the Mask panel (or {{key:edit.mask_edit|Shift+M}}), move the mouse over the preview and press {{key:preview.pen|P}} to draw on the selected clip (click for a corner point, hold and drag for a smooth one, click the first point to close, Enter or Esc to finish). The result is that clip's mask, and no new clip is made.</p>
<ul>
<li>To change the points: when the mask shape is "Path", press {{key:preview.pen|P}} or Enter on the preview, or "Edit path" in the Mask panel. It works like editing a pen path.</li>
<li>Dragging the mask's box, corners or rotation handle moves, scales and rotates the whole path; feather and invert work as for other shapes.</li>
<li>The ◆ beside "Path" keyframes the path: change the points at different times and they move gradually, point by point. When two keyframes have different numbers of points there is no gradual change; the path switches at the next keyframe.</li>
</ul>
<h3>AI background removal</h3>
<p>Select a picture or video clip and press "AI background removal…" in the Mask panel: the AI cuts the subject out of the picture and makes it the clip's <b>path mask</b>. What the project keeps is a pen path, so you can move its points with the pen like any other path (the hair is the one exception, see below). When it is done the path is opened for you to adjust.</p>
<ul>
<li>The window first cuts <b>the frame under the playhead</b> (the first time the models are downloaded: about 98 MB for the cut, and about 22 MB more the first time you click to refine; progress is in Settings ▸ Downloads, and "Download in background" lets you close the window meanwhile). Everything is computed on your computer; nothing is uploaded.</li>
<li><b>Tools</b>: three of them; with all of them the left button means keep and the right button (or Alt + left) means take away. <b>Click</b>: click a thing and the AI finds the whole thing (a click on something too big, such as the whole background, is not taken). <b>Mark</b>: draw a line and the AI finds the whole thing the line goes through; what the line covers always counts. <b>Brush</b>: paint straight onto the cut to fix an edge; what you paint is what you get; set the size with "Brush size". "Undo last step" and "Redo" step back and forth.</li>
<li><b>Zooming</b>: the wheel zooms at the pointer, a drag pans (with Mark and Brush: the middle button, or Space + drag), Ctrl+0 fits the picture again.</li>
<li><b>On Android</b>: a tap means keep, holding for about half a second and letting go means take away; pinch to zoom, move two fingers to pan. To take something away with Mark or Brush, press "Take away what I tap or paint" first. A frame takes a tablet about 2 seconds and about 1 GB more memory.</li>
<li>Higher <b>Detail</b> means more points on the path, closer to the edge; <b>Threshold</b> is how sure the AI must be that a place is the subject; <b>Grow / shrink</b> pushes the outline out or in; <b>Remove small bits</b> throws away separate specks and small holes; <b>Feather</b> goes into the mask. The outline is redrawn at once as you drag them.</li>
<li>A video clip can be cut as "The whole clip": a frame is cut every "Sampling interval", the outline is followed from frame to frame and kept as path keyframes (every outline keeps its number of points, so the frames between are blended). "Smoothing across frames" evens out the shiver from frame to frame. The frame you refined with clicks in the window is used as you left it. It takes a while: a frame takes a few seconds.</li>
<li><b>Keep the hair</b>: a path can only make hard edges, not single half-see-through hairs. So while this is ticked, the ring of fine, half-see-through hair round the path is kept as one small grey picture laid next to the path (the only bitmap in the project). It is found again from the edges the AI sees in the picture, not cut out hair by hair, so fine hair only goes so far. "Hair" in the Mask panel switches it off at any time; it does not move when you edit the path with the pen. A whole video clip has no hair.</li>
<li>Applying is one undo step. To redo one frame later, put the playhead there and press "AI background removal…" again; that frame becomes a keyframe of the path.</li>
</ul>
<h3>Using a path as a mask</h3>
<p>Select a shape or path, Ctrl+click the clips to cut, and use Edit ▸ Use path / shape as mask (or right-click). Those clips are masked by it, and the path itself becomes "mask only": it is not drawn, is dimmed on the timeline and marked "Mask only", while other clips on its track show as usual. To make it appear again, right-click it on the timeline or preview ▸ Show this clip.</p>
<h3>Path animation</h3>
<ul>
<li><b>Moving a clip along a path</b>: select the clip, then Properties ▸ Transform ▸ Follow path, and pick a shape or path clip. "Path progress", 0–100%, goes from the start of the path to its end; keyframe it with ◆ or drive it with a curve or [[guide:driven|LFO]]. Position X / Y become offsets from the path. When the path clip moves or rotates, the clips following it go with it. A following clip cannot be dragged directly in the preview. "Distance from path" makes the clip travel beside the path (positive is above a path running to the right); "↻ Turn with path" turns it the way it is going; "Loop" brings progress past 100% or under 0% round from the other end; "Reverse" goes backwards. In a 3D scene, when the path clip has a Z position or an X / Y turn, its followers go along it in space (their depth too). A camera object following a path stands on it, and with ↻ Follow rotation on it looks the way it goes; a camera's Look at keeps it looking at one object (as Blender's Track To), before the way it goes.</li>
<li><b>Laying text along a path</b>: select a text clip and pick a path under "Text on path" in Properties; each character sits on the path and turns to its direction. Keyframe "Text start" to slide the text; left, center or right alignment decides which end of the text the start refers to. Position X / Y become offsets from the center of the path.
<ul>
<li><b>Letter shape</b>: Turn with path, Stay upright, Bend (the letter shapes bend with the path), Skew (the baseline slopes with the path while upright strokes stay upright), Radial (feet to the path's center). "Letter angle" turns each letter further (not used by Bend).</li>
<li><b>Spacing</b>: As spaced, Fill the path (the letter spacing is adjusted so the text fills it) or Repeat (the same text over and over; on a closed path it joins up into a full circle). Fill and Repeat can leave a start and end margin.</li>
<li><b>Past the ends</b>: letters beyond either end can go on straight, wrap around (keyframe "Text start" for a marquee) or be hidden.</li>
<li><b>Line position, Distance from path, Reverse</b>: the text sits above the line, has the line through its middle or hangs below it, then can be pushed further off; Reverse sets the text from the end of the path backwards.</li>
</ul></li>
</ul>
<p>If you only want the path itself not to show, without using it as a mask, make its track a reference track ({{key:play.reference|R}}): you see it while editing, and it is left out of exports.</p>
<h3>Pasting SVG</h3>
<p>Vector art copied from programs such as Figma or Illustrator is SVG on the clipboard. Pressing {{key:edit.paste|Ctrl+V}} in KiaseCut asks whether to paste it as plain text or as a vector (tick don't ask again to keep the choice); after that {{key:edit.paste|Ctrl+V}} pastes the kept kind and {{key:edit.paste_linked|Ctrl+Shift+V}} the other. The Edit menu also has Paste vector and Paste as text. A vector paste becomes a path clip, edited as this page shows.</p>"""),

    "guide:compound": ("Compounds and groups", """<h1>Compounds and groups</h1>
<p>When there are many clips, you can pack them into one. However you do it, what you get is a <b>compound</b>: a piece of content (with its own tracks and time) that is stored once in the project and can be used in several places. The only difference is its <b>canvas</b> (Properties ▸ Canvas, changeable at any time):</p>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th></th><th>Canvas</th><th>How to make it</th><th>When to use it</th></tr>
<tr><td>Group</td><td>The same as outside: the clips inside sit directly on the outer canvas; it can be expanded on the timeline</td><td>{{key:edit.group|Ctrl+G}}</td><td>Place, move and scale several things (sound too) as one</td></tr>
<tr><td>Compound</td><td>A size of its own: it is placed like a picture; double-click to edit inside</td><td>{{key:edit.compound|Alt+G}}</td><td>Content used in several places (transitions, titles)</td></tr>
<tr><td>Still clip</td><td>A picture made from layers in an editor</td><td>Right-click ▸ Make still clip</td><td>Make a picture (as in Photoshop), then put it on the timeline</td></tr>
<tr><td>Component</td><td>A compound (or still clip) with parameters</td><td>Right-click ▸ Make component / Turn into component</td><td>Titles, transitions, subtitle bars: fill in different words, colors and pictures each time</td></tr>
</table>
<h3>Groups</h3>
<p>Select clips (pictures, text or sound) and press {{key:edit.group|Ctrl+G}} (or right-click ▸ Group). They become one group clip on the highest of their tracks, with positions and times unchanged; sound goes onto the sound tracks inside the group.
A group is also a compound: after duplicating on the timeline ({{key:edit.duplicate|Shift+D}}) or splitting ({{key:edit.split|Ctrl+B}}), both clips use <b>the same content</b>, so changing one changes the other; to separate them, right-click ▸ Make unique (no longer shared). In the static compound's layer editor a copied or pasted group gets content of its own; for a linked copy use {{key:edit.paste_linked|Ctrl+Shift+V}} (Paste linked). Shortening a group only shows less of it: the clips inside are not cut, and they come back when you lengthen it again.
Press a group's ▸ or double-click it to expand it and see its tracks. In the preview a group is a box; drag inside the box to move the whole group, and use the handles on the box to scale and rotate it as one (as with any clip; {{key:preview.grab_rotate|R}} and {{key:preview.grab_scale|S}} work too). {{key:edit.ungroup|Ctrl+Shift+G}} ungroups.
A new group turns and scales about the middle of its content (what shows at the playhead when you make it). For an older group, or after its content has changed, press "Center pivot on content" under "Anchor point" in Properties: the picture at the playhead does not move, and from then on it turns about the new center (when its rotation or scale is animated, it will be in another place at other times). You can also drag the pivot ring itself (hold Ctrl while it is inside the group's box); that does not move the picture at the playhead either.
A group's effects, mask and blend mode act on the whole group.
A track's mute, volume, pan and sound effects move into the group with its clips, and the track is back to its defaults; ungrouping, moving the clips out or deleting the group puts them back (unless that track was changed or is gone). Solo and buses are those of the track the group is on: when one of the tracks is soloed, all of the group is heard; ungrouped, each clip is back in its own bus. When something in a group is muted, right-click ▸ Unmute what is in the group.
"Bottom object is the mask" cuts the clips above to the shape on the group's lowest track (a clipping mask), and "Invert mask" does the reverse.</p>
<h3>Compounds</h3>
<ul>
<li>Select clips and right-click ▸ Make compound clip: they go into a new compound, leaving one clip in their place.</li>
<li>Double-click a compound (or right-click ▸ Edit compound) to edit inside it. The breadcrumbs at the top show where you are; {{key:play.leave_compound|Esc}} or "Up one level" goes back.</li>
<li>A compound is stored once in the project, and several clips can show it at once; a change inside one of them changes every place that uses it. To make one independent, right-click ▸ Make independent.</li>
<li>To take one apart, right-click ▸ Expand onto timeline ({{key:edit.expand_compound|Alt+Shift+G}}): the clips inside go back onto the tracks around it, with its position, size, opacity, speed and trimmed ends worked into each of them, so it looks as it did. While something else uses the same compound, copies come out and the other place is not affected.
The compound clip's own effects, mask and blend mode are left behind (the status bar says which); what the edge of its canvas cut off can now be seen; if it is rotated, flipped or has keyframes, remove those first.</li>
<li>The Compound panel (This project) lists every timeline and compound in the project (on the Design page, still clips and still components only); drag one onto the timeline to use it again. Press "My Library" to see those saved in the Library.</li>
<li>A still clip can be saved as a picture: right-click ▸ Export still clip picture (several can be selected). With the format <b>SVG (vector)</b>, shapes and text stay vectors and are sharp at any size. Layers SVG cannot draw, such as photos, videos and effects, are embedded as pictures, and a list of them is shown afterwards. With "Text to outlines" on it looks the same on every computer; off, the text can still be edited in other programs.</li>
<li>Right-click ▸ Save to Library to use it in other projects (good for transitions, titles and lower thirds).</li>
<li>Timelines are compounds too: the tabs above are the open ones, and "+" adds one. Any compound can be opened in a tab of its own (right-click ▸ Open in a new tab) or dragged into another. "Export" exports the tab you are looking at.</li>
</ul>"""),

    "guide:components": ("Components", """<h1>Components</h1>
<p>A component is a compound you can fill with different content each time (see [[guide:compound|Compounds and groups]]): make a title, caption bar or transition once, and from then on change only its words, colours and pictures. Plain compounds and still clips (see [[guide:retouch|The Design page and still clips]]) can both become components.</p>
<h3>Components</h3>
<p>Turn a compound or still clip into a component (right-click a clip on the timeline ▸ Make component or Turn into component, or right-click it in the Compound panel ▸ Turn into component), then inside it make texts, colors, pictures and visibility <b>parameters</b> (right-click ▸ Make a component parameter).
From then on every clip that uses the component has its own values under "Component parameters" in Properties, which can be keyframed; the ones you have not changed follow the component itself.</p>"""),

    "guide:import": ("Importing from other programs: CapCut, Lunacy", """<h1>Importing from other programs: CapCut, Lunacy</h1>
<p>Work begun in another program can come into KiaseCut to be finished.</p>
<h3>CapCut (Jianying) drafts</h3>
<p>File ▸ Import CapCut / Jianying draft… ({{key:file.import_draft|Ctrl+I}}) and pick the <b>decrypted</b> draft_content.json in the draft's folder (newer versions encrypt it, and an encrypted one cannot be read). Then pick a name and place as for a new project, and KiaseCut makes a new project; the media the draft uses stay where they are.</p>
<ul>
<li>What comes over: video, picture, sound and text clips, their position, scale, rotation, opacity, volume and the keyframes of these, masks, blend modes, speed, some colour adjustments and effects, and sound fades.</li>
<li>What does not is listed after the import under "Some content could not be imported", HSL adjustments and some animations and effects for example. Transitions are not imported and not listed; put them in again in KiaseCut (see [[guide:transitions|Transitions]]).</li>
</ul>
<h3>Project interchange: DaVinci Resolve, Premiere, Final Cut, Kdenlive, Shotcut…</h3>
<p>File ▸ Project interchange has an Import and an Export for each format: OpenTimelineIO (.otio: Resolve, Kdenlive), FCPXML (Final Cut Pro, Resolve), Premiere XML (Premiere Pro, Resolve), EDL (almost every editor) and MLT (Shotcut; Kdenlive's .kdenlive files are read too). An import makes a new project as importing a CapCut draft does, with the media left where they are; an export writes the tab you are looking at.</p>
<ul>
<li>Carried over both ways: cuts and tracks, speed, reverse, freeze frames, cross dissolves, markers, and the words of text clips (not their style). Position, scale, rotation, opacity, volume and their keyframes and sound fades go too, except in an EDL (OTIO keeps them where only KiaseCut reads them).</li>
<li>Compound clips and groups are flattened: the clips inside go onto new tracks above their track, with their times, speed and opacity worked out. KiaseCut's own things - effects, masks, blend modes, 3D, built-in assets, shapes - are not carried and are listed after the export.</li>
<li>Every transition becomes a cross dissolve. An EDL has one picture track and at most four sound tracks, and its dissolves start at the cut; an EDL from another program does not say its frame rate, so the import asks.</li>
</ul>
<h3>Importing from Lunacy</h3>
<p>File ▸ Import Lunacy design…, pick a .free file: every top-level frame of its pages becomes a <b>static component</b> in the Compounds panel, ready to drag onto the timeline. It is not one picture but KiaseCut's own layers: rectangles become shapes, paths and triangles become paths, a combined Shape becomes one path (smaller outlines inside are holes), texts become texts (the font found by its PostScript name; one not installed is listed among the missing fonts), groups and Lunacy's components become groups of the same names, nested as in Lunacy (pass-through, as there), hidden layers come in too on hidden tracks, and the frame's background colour is a plain colour at the bottom. So it stays sharp at any size and no big picture file is kept.
What cannot be a layer (a gradient over other fills, an angular gradient, unusual borders…) is drawn as one SVG of the group it is in, in the project's Media/Lunacy folder; a frame not even an SVG can draw is not imported. Frames bigger than the project's picture are scaled down to fit it.</p>
<p>Importing a CapCut / Jianying draft does this by itself too: a picture the draft uses whose file name (without an "@2x" style ending) and shape are those of a frame of a .free file in the draft's folder or in the .SRC beside it becomes that frame's static component, with the same place, timing and effects; what cannot be drawn keeps its picture. Curved paths (their Bézier handles), rounded corners, lines and ovals (arcs and rings too) become KiaseCut paths too; blend modes are kept; a layer filled with a picture becomes a picture clip (filled the same way, cut to the layer's shape); linear and radial gradients (fills and borders) become KiaseCut's own, a radial one keeping its ellipse; a mask becomes a group with its mask; layer and background blurs become a Blur effect (a background blur with “Apply to backdrop”). Limit: text is laid out KiaseCut's way (line and letter spacing are converted, so a different font looks a little different).</p>"""),

    "guide:sound": ("The Sound page and the mixer", """<h1>The Sound page and the mixer</h1>
<p>Switch to "Sound" at the bottom middle of the window and the whole window becomes the sound page ("Edit" switches back). A still clip has no sound: with one open you come to the timeline here, and going back takes you to that still clip again; double-clicking a still clip here opens it on the Design page. At the top left is the timeline's waveform, at the top right the effects of the selected channel, and below are the mixer, the Master and the output spectrum.</p>
<h3>The path sound takes</h3>
<p>Clip (volume, fades) → <b>the clip's effects</b> → added to the other clips on the same track (and sound routed in from elsewhere) → <b>the track's effects</b> → pan and fader → along the routing to the Master, a bus or another track → <b>the Master's effects</b> → master volume.
Compounds and groups are mixed inside first, then come outside as one clip. What you hear is the same as what you export.</p>
<h3>Mixer</h3>
<ul>
<li>There is a strip for each track, each bus and the Master, with effects, pan, fader, mute (M) and solo (S). Click one to select it and its effects show at the top right; clicking a clip on the timeline shows that clip's effects.</li>
<li>The large "+" button adds a bus. Drag the divider between the Master and the spectrum to widen the spectrum; its place is remembered.</li>
<li><b>Selecting several</b>: Ctrl+click adds or removes, Shift+click selects a range. Dragging one fader or pan changes the others by the same amount; M, S, adding effects and applying presets apply to all of them too (each gets its own copy of an effect).</li>
<li><b>Order and color</b>: drag names left and right to reorder (this only changes the mixer, not the tracks on the timeline). Right-click a name to change its color, rename it, or delete the selected buses at once.</li>
</ul>
<p>A track's volume can be set on the timeline too: right-click the track's name ▸ Track volume… and type it in dB (−60 or lower is silent).</p>
<h3>Recording</h3>
<ul>
<li>Press the <b>R</b> button in a sound track's header on the timeline to arm that track (hold and drag across several to arm them together); an armed track shows the microphone's level under its header.</li>
<li>{{key:play.record|Shift+R}} (Play menu ▸ Record) records from the playhead: the other tracks play as usual, and the microphone is not played back. Press it again, or Space, to stop.</li>
<li>While recording, a red clip on the track grows its waveform as you go; recording carries on past the end of the timeline. Where a clip is already in the way, the new recording goes on a new sound track right below and the clip that was there is left alone.</li>
<li>The recorded files are in a folder of their own inside the project's Media folder and in the library's Recordings folder (for a project not saved yet, they are moved there at its first save).</li>
<li>Right-click the header ▸ Recording input picks the microphone for that track; "Count-in before recording" in Settings ▸ Habits counts 1 to 3 seconds down before it starts.</li>
</ul>
<h3>Effects</h3>
<ul>
<li>"+ Add effect" adds to the end of the effect chain, which is processed from top to bottom; ↑↓ change the order.</li>
<li>The <b>Equalizer (EQ)</b> in a clip's Properties ▸ Sound is the parametric EQ in the first place of its chain: it is the same one wherever you change it. When the first effect is not an EQ, "Enable" puts one at the front; "Reset" takes it away.</li>
<li>They are grouped as: gain, EQ and filters (DC offset removal among them); dynamics (compressor, gate, expander, limiter, clipping, transient shaper, dynamic EQ, multiband compressor); space and channels (reverb, convolution reverb, delay, ping-pong delay, width, balance and so on); modulation (chorus, flanger, phaser, tremolo); distortion and color (saturation, bass enhancement, exciter, tape, bitcrusher); voice (de-esser, pitch shift, noise reduction).</li>
<li><b>DC offset removal</b>: takes away the DC component that pushes the whole waveform up or down (some audio interfaces and microphones add one). It is a very low high-pass, at 5 Hz by default, and leaves what you can hear as it is.</li>
<li><b>De-esser</b>: turns sharp "s" and "ts" sounds down only while they sound. It listens to the level around the "Frequency" (the lower the "Q", the wider), turns down as far as it goes over the "Threshold", at most the "Max reduction". In "Split band" mode only that band is turned down, in "Wideband" the whole sound. Tick "Listen to the detected band" to hear what it hears, to find the frequency (usually 4–9 kHz).</li>
<li><b>Transient shaper</b>: changes how loud the start and the tail of each sound are. It does not depend on how loud the sound is, so there is no threshold. Turn "Attack" up for more punch from drums and plucked strings, down to soften them; turn "Sustain" up to bring out the ring and room, down for a drier, tighter sound.</li>
<li><b>Ping-pong delay</b>: the echoes bounce between left and right. At 100 % "Bounce" the first echo is on the left, the second on the right and so on; at 0 % they are all in the middle. "Darker echoes" is a low-pass each bounce goes through: the lower it is, the duller the later echoes.</li>
<li><b>Dynamic EQ</b>: one bell EQ band that only acts when that band gets too loud. It listens to the level around the "Frequency"; over the "Threshold" it changes the gain as a compressor of that "Ratio" would, up to the "Range": negative cuts (for example a resonance, only while it rings), positive boosts. The curve shows the most it will do. It takes a [[guide:sound_routing|side-chain]] too: for example cut the music's mids only while someone speaks.</li>
<li><b>Multiband compressor</b>: splits the sound at two "Crossover" points into low, mid and high bands, compresses each on its own and adds them back, for example to hold down a boomy low end without touching the voice. Each band has its own threshold, ratio and make-up gain; "solo" lets you hear only that band (several can be soloed at once), "bypass" lets it through as it is. With all three bypassed the sound comes out exactly as loud as it went in.</li>
<li><b>Pitch shift</b>: raises or lowers the pitch by "Semitones" (up to 24 either way), "Fine tune" going on in hundredths of a semitone, without changing the speed. The sound comes out about 0.025 s late, which the engine lines up by itself. It is simple and has little delay, but it is not studio grade: shifted sound gets a little rough, and some frequencies come out quieter (by up to about 3 dB).</li>
<li><b>Noise reduction</b>: finds the noise that is always there (hiss, air conditioning, hum) by itself and turns it down by up to "Reduction". No need to record a piece of noise first: at each frequency it takes the quietest of about the last 1.5 s as the noise, so it is still looking for the first second or two. The higher the "Sensitivity", the more it takes away (too high and voices get thin); the higher the "Smoothing", the less what is left of the noise twinkles. Note: a sound held quite unchanged for longer than 1.5 s (a long note, a drone) is taken for noise too. The sound comes out about 0.04 s late, which the engine lines up by itself.</li>
<li><b>Convolution reverb</b>: puts the sound into a space through an "impulse response" (the ring of a clap or a pop recorded in a real room). For the "Impulse response" pick the built-in small room, big hall or church, or "Own file" and then a sound file under "File" (wav, flac, mp3…; up to its first 10 s are used). "Wet" and "Dry" are how loud the reverb and the original are, "Pre-delay" starts the reverb a little later, "Wet low cut" and "Wet high cut" shape its frequencies. The impulse response file goes with the project like video media: saved as a relative place, listed in the missing files window when it cannot be found, copied in when media is collected. The sound comes out about 0.01 s late, which the engine lines up by itself.</li>
<li>On the EQ you can drag bands right on the curve (the wheel changes Q, double-click turns a band on or off, right-click chooses its type); on the dynamics graphs you can drag the threshold and ratio.</li>
<li>When a reverb, convolution reverb or delay (ping-pong too) is on a clip, its tail keeps ringing after the clip ends.</li>
<li>"Presets" saves the whole effect chain to the Library, or applies one to another clip, track, bus or the Master (added after the effects already there).</li>
</ul>
<h3>Making values move</h3>
<ul>
<li>The ◇ beside a parameter adds a keyframe at the playhead. Faders and pans have one too (the Master's is the master volume); for mute, right-click M. For a clip's effects, the curve can also be seen and edited in "Keyframe curves" on the Edit page. Keyframes on tracks, buses and the Master use the timeline's time.</li>
<li>A fader, pan or M with keyframes follows the playhead; dragging it while paused changes the point at the playhead (or adds one).</li>
<li>Right-click a parameter (on a node too) to <b>bind it to a global parameter</b> (through a mapping), write a custom [[guide:expr|expression]] or give it an [[guide:driven|LFO]]; bound fields have a frame around them.</li>
</ul>
<h3>Automation lanes: editing on the timeline</h3>
<p>Press "Auto" in a track's header and its automation lanes open under the track, lined up with the waveform: one lane per parameter. Those of the buses and the Master are at the bottom of the timeline.</p>
<p>Faders, pans, sends and effect parameters can also be bound to a global parameter, given an [[guide:expr|expression]] or an [[guide:driven|LFO]] from their right-click menu: an LFO that swings the pan from side to side, for example. What a number follows is written under the lane's name, and its number in the mixer has a frame. Mute has keyframes only.</p>
<ul>
<li><b>Choosing parameters</b>: right-click the "Auto" button, a bus's or the Master's row, or a lane's name, and tick volume, pan, mute, send levels or any effect's parameters (◆ marks those that have keyframes). The same is in the right-click menus of track headers, mixer strip names and effect parameters. Open lanes also show on the Edit page.</li>
<li><b>Adding and deleting points</b>: double-click to add a point, double-click a point to delete it. Drag a box over empty space to select many points (across several lanes too), Ctrl+click to add to the selection, Delete to remove them, Ctrl+C and Ctrl+V to copy them to the playhead.</li>
<li><b>Moving</b>: points snap to frames, clip edges and the playhead; hold Ctrl for no snapping, Shift to move in one direction only. Drag the line between two points to move both up or down. On a lane with no points, dragging the line changes its value.</li>
<li><b>Curves</b>: hold Alt and drag the line between two points to bend it; selected bent points show handles for fine adjustment (Shift: across or up and down alone; Alt: one side alone). The right-click menu has linear, ease in, ease out, ease in and out and hold, and lets you type a value.</li>
<li>Drag a lane's lower edge to change its height; ✕ only hides it, the keyframes stay.</li>
</ul>
<h3>Recording while playing</h3>
<p>Drag a fader, a pan or an effect slider during playback and the movement is recorded as keyframes, tidied to a few points on release; one undo removes it all. Controls that already have keyframes are always recorded, and return to their old curve afterwards. For those without any, press "● Record automation" beside the play button first; they stay at the value where you let go. Recording also ends when playback stops, jumps or loops back to the start.</p>
<p>Keyframes of the master volume belong to the timeline (or compound) they were made in. Edits that push everything earlier or later (such as ripple delete) do not move the keyframes of tracks, buses and the Master.</p>"""),

    "guide:sound_routing": ("Routing, side-chains and sound nodes", """<h1>Routing, side-chains and sound nodes</h1>
<p>Sound on the mixer can be sent anywhere, the loudness of one sound can drive an effect on another, and sound effects can be wired from nodes. Read [[guide:sound|The Sound page and the mixer]] first.</p>
<h3>Routing</h3>
<p>As in FL Studio, each channel can send to any number of others, and tracks and buses can receive sound from others. With no routing of its own, a channel goes to the Master.</p>
<ul>
<li>Select one channel (or several): the lines under the mixer show where its sound goes.</li>
<li>The <b>▲</b> at the bottom of every other strip: press to connect or disconnect. A filled ▲ means connected; a dashed outline means only some of the selected channels are. One that cannot be pressed would make a loop.</li>
<li>Once connected, the knob beside it is the <b>send level</b>: drag up and down (Shift for fine steps), double-click for 0 dB.</li>
<li>Right-click a ▲ or knob for "Connect only to this one" (removes the other routes), pre-fader send and send level keyframes.</li>
<li>"Send to a new bus" in a name's right-click menu makes a bus and reroutes the selected channels to it, so you can process them together.</li>
<li>When you solo a channel, you hear what it sends to; you also hear what is sent into it (only the part that goes through it).</li>
</ul>
<h3>Side-chains</h3>
<ul>
<li><b>Side-chain</b>: the "Side-chain" of the compressor, gate, expander, de-esser and dynamic EQ can be another track or bus. For example, put a compressor on the music track with the voice as its side-chain, and the music gets quieter whenever someone speaks.</li>
</ul>
<h3>Sound node effects</h3>
<p>"Sound node effect" under Add effect is another way to make effects: wire them yourself in a node graph. Press {{key:node.add_menu|Shift+A}} on the graph to add a node, drag from sockets to wire, and drag a node onto a wire to insert it.
You can process the left and right channels apart and merge them again, add several paths together with "Mix", and bring in another track or bus with the "External input" node (into a compressor's side-chain socket). It works like the picture node editor.</p>
<ul>
<li><b>Crossover</b>: one sound in, three out (low, mid, high), cut at the "Crossover" points (24 dB per octave). Put effects on each and add them back with "Mix" to build your own multiband processing; added back with nothing in between, the sound is exactly as loud as before. The crossover points can be wired to numbers.</li>
<li><b>M/S split, M/S merge</b>: split stereo into the middle (M, what both sides share) and the sides (S, where left and right differ), process each and merge them again. For example add reverb only to S to widen the sound, or compress only the voice in M. Split and merged straight back, it is the sound as it was.</li>
</ul>
<h3>Passing values between nodes</h3>
<p>Each number and menu parameter of a sound node has a small gray dot on its left. Drag the output of a <b>value node</b> onto it (or let go anywhere on that row), and the parameter becomes the number coming in:</p>
<ul>
<li>A wire takes priority over keyframes and global parameter bindings; remove it and the old value returns. A number outside the parameter's range stops at the limit.</li>
<li>A wired field shows the current value and cannot be dragged; right-click to remove the wire. Sound wires and value wires cannot be joined.</li>
<li>Values update about every 0.01 s. The limiter's "Look-ahead" cannot be wired.</li>
</ul>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Node</th><th>The value it gives</th></tr>
<tr><td>Level → value</td><td>Takes a sound wire and gives the loudness (0～1) inside a box on its spectrum</td></tr>
<tr><td>Envelope follower</td><td>Takes a sound wire and gives how loud the whole sound is now (0～1): "Detect" is peak or RMS, "Level for 0" and "Level for 1" are its range, "Attack" and "Release" the time the number takes to rise and fall. It looks at no spectrum, so it reacts faster and costs less than Level → value. Like Level → value it only works inside this node graph; for pictures use a global parameter's ♪</td></tr>
<tr><td>Value</td><td>A number (can be keyframed or bound to a global parameter)</td></tr>
<tr><td>Global parameter</td><td>Pick a global parameter and read its current value (for a vector, one of its components). Parameters that follow sound with ♪ can be read too. The choice is not remembered when saved as a sound effect preset</td></tr>
<tr><td>Math</td><td>The same 41 operations as the picture nodes' Math</td></tr>
<tr><td>Map Range</td><td>Moves one range to another; unlike the picture version it also has "Logarithm", for parameters such as frequency</td></tr>
<tr><td>Clamp</td><td>Holds a number between the minimum and maximum</td></tr>
<tr><td>Float Curve</td><td>Puts a number through a curve that you edit inside the node (click to add a point, select one and press Delete to remove it). The curve is drawn from 0 to 1, and numbers beyond that follow the slope at each end; with Factor at 0 you get the original number</td></tr>
<tr><td>Mix (value)</td><td>Takes a value between A and B by the factor; with "Clamp factor" off it can go past both ends</td></tr>
<tr><td>Scene Time</td><td>Two outputs: seconds, and progress (0～1). In a clip's effects it is the clip's own time; on a track, bus or the Master it is the timeline's time</td></tr>
<tr><td>LFO</td><td>A number swinging along an LFO's wave, set up as the picture LFO node and a global parameter's LFO are (double-click it, or right-click ▸ Edit LFO…). With nothing wired into "Time" it follows the scene time; wired, the number coming in is the seconds. The node draws two seconds of its wave. It is worked out about every 0.01 s, so faster than 20 Hz it steps</td></tr>
<tr><td>Integer, Boolean, Menu</td><td>A fixed integer, a switch (0 or 1), the number of an option (option 1 is 0)</td></tr>
<tr><td>Switch</td><td>Gives True when on and False when off. A number into the switch above 0.5 counts as on</td></tr>
<tr><td>Index Switch</td><td>Gives one of the numbers by index (from 0); out of range gives 0. "Count" is at most 8</td></tr>
<tr><td>Menu Switch</td><td>Picks a number with a menu; right-click an option to rename it. The menu can be wired or bound to a global parameter</td></tr>
</table>
<p>The box of <b>Level → value</b> works like the ♪ of global parameters: left to right is the band, the bottom edge is 0 and the top is 1, dragged right inside the node; "Attack" and "Release" are how long the value takes to rise and fall. To use another track's sound (a side-chain), connect "External input" to it. It measures while playing, so the node only shows values during playback, about 0.01 s later than ♪, and its values can only be used within this node graph. For pictures, use a global parameter's ♪, or a Sound source in a picture node graph. When the sound is measured after an effect with a delay, such as a limiter, the connected parameter is lined up in time automatically.</p>"""),
}
