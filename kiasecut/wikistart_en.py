"""English of wikistart.py: the same 入門 pages with the same parts (tests/test_wiki.py holds them to each other). Change a page
there and change it here too. The interface's words are written as the English interface shows them."""

GUIDES_START = {
    "guide:start_what": ("What editing is", """<h1>What editing is</h1>
<p>Nothing to do yet on this page: first, what editing a video actually means. Every later page uses the words from here.</p>
<h3>A video is a row of pictures</h3>
<p>A video is really a lot of pictures shown quickly one after another, so the eye sees them move. Each picture is a <b>frame</b>.</p>
<p>How many are shown in a second is the <b>frame rate</b>, in <b>fps</b> (frames per second). 30 fps is 30 pictures a second. More is smoother, but the file is bigger too.</p>
<p>How big each picture is, is the <b>resolution</b>, written "width × height" in pixels (the little dots of the screen). 1920 × 1080 is the most common "1080p" landscape picture; a phone's portrait video is 1080 × 1920.</p>
<h3>What editing does</h3>
<p>You have some <b>media</b>: videos you shot, photos, music, recordings. Editing means:</p>
<ol>
<li>Putting the media you want to use in order.</li>
<li>Cutting out what you do not want (a slip of the tongue, a shaky shot, a long pause).</li>
<li>Adding text, music and effects.</li>
<li>Finally <b>exporting</b>: the program draws what you arranged frame by frame and saves it as a new video file.</li>
</ol>
<p>Everything you do in KiaseCut is only "how it is arranged", kept in the <b>project</b>. <b>Your media files are never changed</b>: cutting a part out only means that part is not played; the file stays whole and you can pull it back any time. So try things freely, and undo ({{key:edit.undo|Ctrl+Z}}) when something goes wrong.</p>
<h3>The timeline</h3>
<p>The <b>timeline</b> is where media are arranged: a ruler across, the start of the video on the left and later times to the right. Media put on it become blocks called <b>clips</b>; the longer a clip, the longer it plays.</p>
<p>A red line on the timeline is the <b>playhead</b>: the preview shows the picture at its time. Many things (splitting, adding text) are done "at the playhead".</p>
<h3>Try it yourself</h3>
<ol>
<li>Take a video from a phone and guess its frame rate and resolution (the camera's settings usually show them, for example "1080p 30fps").</li>
<li>Think of a short video you want to make: which media, what to cut out, what text and music to add. The next pages follow it step by step.</li>
</ol>
<p>Words you do not know are in the [[guide:words|Glossary]].</p>"""),

    "guide:start_screen": ("The screen", """<h1>The screen</h1>
<p>KiaseCut's window is made of several parts called <b>panels</b>. At first you only need the five below; the others come when they are needed.</p>
<p align="center"><img src="shot:start_screen"></p>
<ol>
<li><b>The menu bar</b> (at the top): File, Edit, Playback… every command is there, with its shortcut written beside it.</li>
<li><b>Media</b> (top left): the videos, pictures and sounds you imported. Its tabs also have "Basic objects" (solid colours, shapes, text styles: things that need no file).</li>
<li><b>Preview</b> (in the middle): the picture at the playhead; you can also drag and resize things right on it.</li>
<li><b>Properties</b> (top right): select a clip on the timeline and all its settings are listed here: position, size, opacity, text, volume…</li>
<li><b>Timeline</b> (at the bottom): where the clips are arranged.</li>
</ol>
<p>At the bottom of the window, in the middle, are three tabs, "Edit / Sound / Design": each turns the whole window into an arrangement for a different job. At first just stay on "<b>Edit</b>".</p>
<h3>A panel is gone</h3>
<p>The ✕ at the top right of a panel closes it. Open a closed panel again from the "Window" menu; if the whole arrangement is a mess, "Window ▸ Reset current layout" puts it back as it was.</p>
<h3>Where the help is</h3>
<p>Press {{key:help.wiki|F1}} any time (or "Help ▸ Offline Wiki") to open this help. The search field on the left finds features and words.</p>
<h3>The text is too small, or you want another language</h3>
<p>"File ▸ Settings…" ({{key:file.settings|Ctrl+,}}), under "General", has "Interface scale" and "Language"; they take effect when the program is opened again.</p>
<h3>Try it yourself</h3>
<ol>
<li>Move the mouse over each panel and find the five places above.</li>
<li>Close the "Properties" panel and open it again from the "Window" menu.</li>
<li>Press {{key:help.wiki|F1}} to open the help and search for "playhead".</li>
</ol>"""),

    "guide:start_project": ("Your first project", """<h1>Your first project</h1>
<p>Each video is a <b>project</b> in KiaseCut: it remembers which media you used, how they are arranged and what you added. On this page you make one and save it.</p>
<h3>Making a project</h3>
<ol>
<li>When KiaseCut opens you first see the <b>Project manager</b>: a card for each project. You can come back to it any time with "File ▸ Project manager…" ({{key:file.project_manager|Ctrl+Shift+O}}).</li>
<li>Press "New project…".</li>
<li>Pick a <b>Resolution</b> and a <b>Frame rate</b>. Not sure? For a landscape video pick "1920 × 1080 landscape", for a phone's portrait video "1080 × 1920 portrait"; use the same frame rate as your media (phone videos are usually 30 or 60 fps).</li>
<li>Press "Start": you have an empty project.</li>
</ol>
<p align="center"><img src="shot:start_new_project"></p>
<p>Better not change the resolution later: everything in the picture is placed for that size.</p>
<h3>Saving</h3>
<ol>
<li>Press {{key:file.save|Ctrl+S}} (or "File ▸ Save project").</li>
<li>The first time, it asks for the <b>Project name</b> and the <b>Location</b>; press "Create project".</li>
<li>After that {{key:file.save|Ctrl+S}} just saves. A "*" at the end of the window's title means there are changes not saved yet.</li>
</ol>
<h3>The project folder</h3>
<p>Saving makes a <b>project folder</b> that holds everything of the project: the project file (.kiasecut.json), Media (a copy of the media you import goes here) and Exports (where exported videos go by default). Copy the whole folder to another computer and the project opens there.</p>
<p>"File ▸ Open project folder" opens it.</p>
<h3>A mistake: undo</h3>
<p>{{key:edit.undo|Ctrl+Z}} is <b>undo</b>: back to before the last step. Keep pressing it to go back step by step. Went back too far? {{key:edit.redo|Ctrl+Y}} (or {{key:edit.redo|Ctrl+Shift+Z}}) is <b>redo</b>. So there is no need to fear a wrong key while editing.</p>
<h3>The program crashed: auto-save</h3>
<p>{{setting:autosave_min|Every 5 minutes}} KiaseCut keeps an extra copy of changes not saved yet, an <b>auto-save</b> (in {{setting:autosave_dir|the KiaseCut/auto-save folder of your Documents}}; your project file is not overwritten). If the program crashes or the power goes, the next start asks whether to open the auto-save; press "Recover", then remember to save with {{key:file.save|Ctrl+S}}.</p>
<p>How often it saves and how many it keeps are in [[set:folders/autosave|File ▸ Settings… ▸ Folders and storage]]. The auto-save is only a safety net: still press {{key:file.save|Ctrl+S}} yourself.</p>
<h3>Try it yourself</h3>
<ol>
<li>Make a 1920 × 1080, 30 fps project and save it as "My first video".</li>
<li>Look inside it with "File ▸ Open project folder".</li>
<li>Close KiaseCut, open it again and open the project from the Project manager.</li>
</ol>"""),

    "guide:start_media": ("Bringing in media", """<h1>Bringing in media</h1>
<p>To edit, first bring videos, photos and music into the project, then arrange them on the timeline.</p>
<h3>Importing</h3>
<ol>
<li>Press "Import media" in the "Media" panel (or "File ▸ Import media…", {{key:file.import_media|Ctrl+Shift+I}}).</li>
<li>Choose the files to use (several at once is fine); they show up in the list of the Media panel.</li>
</ol>
<p>You can also drag files from your file manager into the Media panel.</p>
<h3>Onto the timeline</h3>
<ol>
<li>Drag a file from the Media panel onto the timeline and let go. It becomes a <b>clip</b>.</li>
<li>Or: put the playhead where you want it and double-click the media; it is added at the playhead.</li>
</ol>
<p>Several media dragged at once go one after another; hold Alt while dragging to stack them at the same time. In a still clip they are stacked.</p>
<h3>Clips and tracks</h3>
<p>The rows across the timeline are <b>tracks</b>. There are two kinds:</p>
<ul>
<li><b>Picture tracks</b> (V1, V2…): videos, pictures, text, shapes.</li>
<li><b>Sound tracks</b> (A1, A2…): music, recordings.</li>
</ul>
<p align="center"><img src="shot:start_tracks"></p>
<p><b>A higher picture track covers the ones below it</b>, like photos piled on a table: the text on V2 lies over the video on V1. So to put text over a video, put it on a higher track than the video.</p>
<p>Drag a clip where something already is and KiaseCut opens a new track beside it, so nothing is covered up.</p>
<h3>Media that need no file</h3>
<p>The "Basic objects" tab beside "Media" has solid colours, gradients, shapes and text styles, ready to drag onto the timeline. With no media at hand, practise with them first.</p>
<div class="android"><p><b>On Android</b>: the first time, KiaseCut needs the "All files access" permission to read your videos. The file window of an import has DCIM (the camera's), Movies, Download and other folders on its left. To drag media onto the timeline, hold your finger on it for a moment, then drag.</p></div>
<h3>Try it yourself</h3>
<ol>
<li>Import a video and a photo.</li>
<li>Drag the video to the start of the timeline and put the photo after it.</li>
<li>Drag a shape from "Basic objects" onto the track above the video and see it cover the video in the preview.</li>
</ol>"""),

    "guide:start_cut": ("Cutting: split, delete, ripple trim", """<h1>Cutting: split, delete, ripple trim</h1>
<p>This is the heart of editing: taking out what you do not want. First how to look and move around, then three ways to cut.</p>
<h3>Playing and moving the playhead</h3>
<ul>
<li>Space: play / pause.</li>
<li>{{key:play.back|←}} {{key:play.forward|→}}: one frame back or forward; {{key:play.back_second|Shift+←}} {{key:play.forward_second|→|Shift+Right}}: a second at a time.</li>
<li>{{key:play.start|Home}} / {{key:play.end|End}}: jump to the start or the end.</li>
<li>Click or drag on the ruler at the top of the timeline: the playhead jumps there.</li>
</ul>
<h3>Changing a clip's length and place</h3>
<ul>
<li>Drag the middle of a clip: move it (to another time, or onto another track).</li>
<li>Drag the left or right edge: shorten its start or end (or pull it back). What you shortened is not gone; pull the edge back and it is there.</li>
<li>Ctrl+wheel: zoom the timeline in and out; zoom in for fine cuts.</li>
</ul>
<h3>Way one: split and delete</h3>
<ol>
<li>Put the playhead where you want to cut.</li>
<li>Press {{key:edit.split|Ctrl+B}} ("Edit ▸ Split"): the clip is cut in two at the playhead. With no clip selected, every clip under the playhead is cut.</li>
<li>Click the part you do not want and press {{key:edit.delete|Delete}} (or {{key:edit.delete|X}}).</li>
</ol>
<p>After deleting, <b>a gap is left</b> there (it plays black). To close it you have to drag the later clips over yourself.</p>
<h3>Way two: {{key:edit.trim_left_ripple|Q}} / {{key:edit.trim_right_ripple|W}} ripple trim</h3>
<p>The most common case: a sentence in the middle of a video went wrong; you want it out and the rest joined up with no gap. That is {{key:edit.trim_left_ripple|Q}} and {{key:edit.trim_right_ripple|W}}:</p>
<ul>
<li><b>{{key:edit.trim_left_ripple|Q}} (ripple trim start)</b>: cuts off the part of the clip <b>left of the playhead</b>; the clip and the clips after it move up to fill the time.</li>
<li><b>{{key:edit.trim_right_ripple|W}} (ripple trim end)</b>: cuts off the part of the clip <b>right of the playhead</b>; the clips after it move up.</li>
</ul>
<p>Cutting out a wrong sentence in the middle:</p>
<ol>
<li>Put the playhead where the wrong sentence <b>starts</b> and press {{key:edit.split|Ctrl+B}} to cut there.</li>
<li>Move the playhead to where the sentence <b>ends</b>.</li>
<li>Press {{key:edit.trim_left_ripple|Q}}: from the cut to the playhead is gone, the rest joins up, and the playhead stops where they join.</li>
</ol>
<p align="center"><img src="shot:start_ripple_before"></p>
<p align="center"><img src="shot:start_ripple_after"></p>
<p>Above is before {{key:edit.trim_left_ripple|Q}}, below is after: the later clip has moved up, no gap.</p>
<p>{{key:edit.trim_left_ripple|Q}} / {{key:edit.trim_right_ripple|W}} work on the <b>selected clips</b>; with none selected, on every clip under the playhead. Only the later clips <b>on the same track</b> move up; other tracks (the music, say) do not move.</p>
<h3>{{key:edit.trim_left|Shift+Q}} / {{key:edit.trim_right|Shift+W}}: trimming without closing the gap</h3>
<p>{{key:edit.trim_left|Shift+Q}} and {{key:edit.trim_right|Shift+W}} also cut off what is left or right of the playhead, but the later clips <b>do not</b> move: a gap is left. Use them when the later clips must keep their time, say on a beat of the music.</p>
<h3>{{key:edit.ripple_delete|Shift+Delete}}: ripple delete</h3>
<p>Select a whole clip and press {{key:edit.ripple_delete|Shift+Delete}} ("Edit ▸ Ripple delete"): it goes and the later clips move up. The only difference: {{key:edit.delete|Delete}} leaves a gap, {{key:edit.ripple_delete|Shift+Delete}} does not.</p>
<h3>The difference in one table</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Keys</th><th>What goes</th><th>Leaves a gap?</th></tr>
<tr><td>{{key:edit.split|Ctrl+B}}, then {{key:edit.delete|Delete}}</td><td>The part you selected after cutting</td><td>Yes</td></tr>
<tr><td>{{key:edit.trim_left_ripple|Q}} / {{key:edit.trim_right_ripple|W}}</td><td>Left / right of the playhead</td><td>No</td></tr>
<tr><td>{{key:edit.trim_left|Shift+Q}} / {{key:edit.trim_right|Shift+W}}</td><td>Left / right of the playhead</td><td>Yes</td></tr>
<tr><td>{{key:edit.ripple_delete|Shift+Delete}}</td><td>The whole selected clip</td><td>No</td></tr>
</table>
<div class="android"><p><b>On Android</b>: with no keyboard these are all in the "Edit" menu: Split, Ripple trim start (later clips move up), Ripple trim end (later clips move up), Delete, Ripple delete. A tap with two fingers is undo, with three fingers redo.</p></div>
<h3>Try it yourself</h3>
<ol>
<li>Put a video on the timeline, cut it in the middle with {{key:edit.split|Ctrl+B}}, delete the second half and look at the gap. Undo with {{key:edit.undo|Ctrl+Z}}.</li>
<li>With {{key:edit.split|Ctrl+B}} and {{key:edit.trim_left_ripple|Q}}, cut two seconds out of the middle of the video and check that the rest joins up with no gap.</li>
<li>Cut the second clip to half its length, once with {{key:edit.trim_right|Shift+W}} and once with {{key:edit.trim_right_ripple|W}}, and compare whether the clips after it moved.</li>
</ol>"""),

    "guide:start_text": ("Adding text", """<h1>Adding text</h1>
<p>Titles, captions, title cards: text on the picture is a clip on the timeline too, which you lengthen, shorten and move like any other.</p>
<h3>Adding some text</h3>
<ol>
<li>Put the playhead where the text should appear.</li>
<li>Press {{key:edit.text|Ctrl+T}} ("Edit ▸ Add text"): a 3-second text clip saying "Enter text" appears at the playhead, on the highest picture track with room, so it lies over the video.</li>
<li><b>Double-click the text</b> in the preview and type yours right there. Press Esc or click elsewhere when done.</li>
</ol>
<p>You can also type in "Content" in the "Properties" panel; the preview follows as you type.</p>
<p align="center"><img src="shot:start_text"></p>
<h3>Font, colour and size</h3>
<p>Select the text clip; in the "Properties" panel:</p>
<ul>
<li><b>Font</b>: click it to pick another font.</li>
<li><b>Size</b>: drag the number (hold and move up or down), or click it and type a number.</li>
<li><b>Color</b>: click the swatch to pick a colour.</li>
</ul>
<h3>Its place</h3>
<ul>
<li>Drag the text in the preview to move it; near the middle of the picture it snaps to the centre line.</li>
<li>Drag the little squares at the corners of its frame to make it bigger or smaller, the dot above it to turn it.</li>
</ul>
<h3>How long it shows</h3>
<p>Drag the start and end of the text clip on the timeline to change when it appears and goes, as with any clip.</p>
<p>Outlines, shadows and nicer styles come in the Basics level, after [[guide:preview|The preview and properties]].</p>
<h3>Try it yourself</h3>
<ol>
<li>Add a title at the start of your video, in a font and colour you like, a third of the way down the picture.</li>
<li>Make the title clip 5 seconds long.</li>
<li>Add "Thanks for watching" at the very end.</li>
</ol>"""),

    "guide:start_music": ("Music and volume", """<h1>Music and volume</h1>
<p>Music and recordings go on sound tracks. On this page you add some music, set how loud it is, and let it come in and go out slowly.</p>
<h3>Some music</h3>
<ol>
<li>Import a music file (mp3, wav, m4a…) and drag it onto a sound track at the bottom of the timeline.</li>
<li>The music is longer than the video: put the playhead at the end of the video, select the music clip and press {{key:edit.trim_right_ripple|W}}; what is left over is cut off.</li>
</ol>
<h3>Volume</h3>
<p>A sound clip has a line across it, the <b>volume line</b>:</p>
<ul>
<li>Drag the line down and the whole clip is quieter; up and it is louder.</li>
<li>Or select the clip and type a number in "Volume %" on the "Sound" tab of "Properties": 100 is as it was, 50 about half, 0 silent.</li>
</ul>
<p>When the music drowns out speech, 20～40 % is usually about right; listen and see.</p>
<h3>Fading in and out</h3>
<p>A <b>fade-in</b> is sound growing slowly from nothing, a <b>fade-out</b> sound dying slowly away. KiaseCut makes them with two <b>keyframes</b>: a keyframe is a mark saying "at this time, the volume is this much", and between two marks the value changes over by itself.</p>
<p>A fade-out at the end:</p>
<ol>
<li>Select the music clip and put the playhead where it should start getting quieter (say 2 seconds before the end).</li>
<li>Press the ◆ beside "Volume %" in "Properties ▸ Sound": this marks "here it is the volume it is now".</li>
<li>Move the playhead to the last frame of the music clip and set the volume to 0. A value that already has keyframes gets a new keyframe at the playhead by itself as soon as you change it (the ◆ fills in), so there is no need to press ◆; pressing it again would remove that keyframe.</li>
<li>Play it: the last 2 seconds get quieter and quieter.</li>
</ol>
<p align="center"><img src="shot:start_volume"></p>
<p>Two points appear on the volume line: those are the keyframes; drag them to change their time and volume. A fade-in is the other way round: 0 at the start, the full volume a second or two later.</p>
<p>A video's own sound works the same way, on the video clip.</p>
<h3>Try it yourself</h3>
<ol>
<li>Put in some music and cut it to the length of the video.</li>
<li>Set the music to 30 %.</li>
<li>Make a 1-second fade-in and a 3-second fade-out.</li>
</ol>"""),

    "guide:start_export": ("Exporting a video", """<h1>Exporting a video</h1>
<p>Done editing: to make a video file you can share or upload, you <b>export</b>. Exporting does not change the project; you can edit more and export again later.</p>
<h3>Exporting</h3>
<ol>
<li>Save first with {{key:file.save|Ctrl+S}}.</li>
<li>Press {{key:file.export|Ctrl+E}} ("File ▸ Export video…").</li>
<li>Have a look at these (when in doubt, leave them as they are):
<ul>
<li><b>File</b>: where it goes and its name. {{setting:export_dir|In the Exports folder of the project folder by default}}, named after the project.</li>
<li><b>Format</b>: "MP4 · H.264 (most compatible)" plays on phones, computers, YouTube and social sites; no need to change it.</li>
<li><b>Range</b>: "The whole video".</li>
<li><b>Resolution</b>: 1× is the project's size (1920 × 1080, say). 0.5× is half as big, and a much smaller file.</li>
<li><b>Quality</b>: "Standard" is fine; "Small file" when the file is too big.</li>
</ul></li>
<li>Press "Export". You see the progress: how many frames are done and about how long is left. "Cancel export" stops it.</li>
</ol>
<p align="center"><img src="shot:start_export"></p>
<h3>Where the file is</h3>
<p>Where the "File" field says. {{setting:export_dir|The Exports folder in the project folder by default}}: open it with "File ▸ Open project folder", then Exports.</p>
<h3>Why it takes a while</h3>
<p>To export, KiaseCut draws every frame again (at 60 fps one minute is 3600 pictures); with many effects it takes longer. The computer is busy while it exports; that is normal.</p>
<h3>Just one picture</h3>
<p>"File ▸ Export current frame…" ({{key:file.export_still|Ctrl+Shift+E}}) saves the frame at the playhead as a picture, handy for a cover.</p>
<div class="android"><p><b>On Android</b>: exported videos are in the Exports folder of your project folder, in Documents by default. To see them in your gallery, move them to Movies or DCIM with a file manager app.</p></div>
<h3>Try it yourself</h3>
<ol>
<li>Export your video with the default settings, find it in Exports and open it in a player.</li>
<li>Export it once more at 0.5× and compare the two files' sizes.</li>
</ol>"""),

    "guide:start_android": ("The Android version", """<h1>The Android version</h1>
<p>KiaseCut also comes for Android, for a tablet or a phone. It is the same program with the same screen as on a computer, used with your fingers.</p>
<p><b>To be honest first</b>: the Android version is still very unstable; it may crash, and some things are hard to hit. A phone's screen is too small, so it is really only for tablets. Save important projects often (the auto-save keeps a copy too), or edit them on a computer.</p>
<h3>Installing</h3>
<ol>
<li>Download the Android APK from the Releases page of KiaseCut on GitHub.</li>
<li>Open the file on the tablet to install it. The system asks whether to allow "installing unknown apps"; allow it, or it will not install.</li>
<li>The first time it opens (and again after a reinstall), KiaseCut opens the system's settings page: turn on "All files access" (manage all files) for it and come back. Without it KiaseCut cannot read your videos or save projects.</li>
</ol>
<h3>Fingers for the mouse</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Fingers</th><th>Is the computer's</th></tr>
<tr><td>A tap</td><td>A left click</td></tr>
<tr><td>Two quick taps</td><td>A double-click</td></tr>
<tr><td>Hold still for about half a second, then lift</td><td>A right click (a menu)</td></tr>
<tr><td>Hold still for a moment, then drag</td><td>A drag (moving a clip on the timeline, say)</td></tr>
<tr><td>Swipe with one finger</td><td>Scrolling</td></tr>
<tr><td>Pinch with two fingers</td><td>Zooming (the preview, the timeline, the node editor)</td></tr>
<tr><td>Move two fingers together</td><td>Moving the view (a middle-button drag on a computer)</td></tr>
<tr><td>Tap with two fingers at once</td><td>Undo ({{key:edit.undo|Ctrl+Z}})</td></tr>
<tr><td>Tap with three fingers at once</td><td>Redo ({{key:edit.redo|Ctrl+Y}})</td></tr>
<tr><td>In the preview, hold the selected clip till it turns white, then put down a second finger</td><td>Scale, turn and move that clip with both fingers (it starts to turn after 8 degrees)</td></tr>
</table>
<p><b>Shift, Ctrl, Alt</b>: these three buttons are at the left of the bar along the top. Tap one and it is held; tap it again to let go. With Shift or Ctrl on, a tap on a clip, a node or a thing in a list adds it to the selection; with Ctrl a drag does not snap; with Alt a drag makes a copy. In the node editor, hold and then drag a line: with Ctrl on it cuts the links it crosses, with Shift on it puts a bend in them.</p>
<p>A short buzz while you hold means it has been picked up.</p>
<h3>No keyboard</h3>
<p>Every shortcut in this help ({{key:edit.split|Ctrl+B}}, {{key:edit.trim_left_ripple|Q}}, {{key:edit.trim_right_ripple|W}}…) has its command in the menu bar too: Split is in the "Edit" menu, for example. With a Bluetooth keyboard and mouse it works as on a computer.</p>
<h3>Where the files are</h3>
<ul>
<li>Importing media: the file window has DCIM (the camera), Movies, Download, Pictures, Music and Documents on its left.</li>
<li>Projects: in the KiaseCut folder of Documents by default.</li>
<li>Exported videos: the Exports folder in the project folder.</li>
</ul>
<h3>The system bars</h3>
<p>KiaseCut uses the whole screen. Swipe in from the edge of the screen to bring up Android's bars (back, home); Android's "back" is Esc in KiaseCut.</p>
<h3>Try it yourself</h3>
<ol>
<li>Install it, turn on the permission and make a project.</li>
<li>Import a video from DCIM; hold it still, then drag it onto the timeline.</li>
<li>Spread two fingers on the timeline to zoom in, then cut the video with "Edit ▸ Split".</li>
</ol>"""),

    "guide:start_trouble": ("When something goes wrong", """<h1>When something goes wrong</h1>
<p>The things that most often happen while editing, and what to do.</p>
<h3>A wrong key</h3>
<p>{{key:edit.undo|Ctrl+Z}} undoes, again and again. Undid too much? {{key:edit.redo|Ctrl+Y}} redoes.</p>
<h3>A clip turns red and says "Missing"</h3>
<p>A project only remembers <b>where</b> a media file is; it does not keep the file itself (except the copies in the Media folder of the project folder after saving). If the file was moved, renamed or deleted, or the USB stick is not plugged in, it cannot be found.</p>
<ol>
<li>Opening the project brings up the "Missing assets" window with the files that cannot be found.</li>
<li>Press "Locate…" and pick where the file is now. Other files from the same folder are found along with it; "Search a folder…" also works.</li>
<li>Tick "Copy found files into the project's Media folder" so it does not happen again.</li>
<li>Press "Skip for now" for what you cannot find yet; deal with it later from "Edit ▸ Relink media…".</li>
</ol>
<p align="center"><img src="shot:start_missing"></p>
<p>To keep it from happening: "File ▸ Collect media into project folder" copies every file the project uses that is not in its folder into it.</p>
<h3>The program crashed</h3>
<p>Open KiaseCut again; it asks whether to recover the <b>auto-save</b>. Press "Recover", then save with {{key:file.save|Ctrl+S}} straight away. (See [[guide:start_project|Your first project]].)</p>
<h3>The preview stutters</h3>
<p>The "1×" under the preview can be set to 1/2×, 1/4× or "Auto": a smaller preview picture plays more smoothly. It only changes the preview; an export's quality stays the same.</p>
<h3>No sound</h3>
<ul>
<li>Check whether the speaker button at the left of the track is off (muted).</li>
<li>Check whether the clip's volume line is pulled all the way down.</li>
<li>Check the preview volume in the preview's "Playback settings".</li>
</ul>
<h3>Reporting a problem</h3>
<p>For a bug in the program you can open an issue on KiaseCut's GitHub: what you did, what happened, and which system you use (Windows / Linux / Android). When the program crashed it leaves a record in KiaseCut/crashReport in your Documents; attach that too.</p>
<h3>Try it yourself</h3>
<ol>
<li>Import a picture, put it on the timeline and save; close KiaseCut and rename that picture in its folder (if it is not in the project folder).</li>
<li>Open the project again and link it back with "Locate…".</li>
</ol>
<p>That is all the lessons of Getting started. The Glossary after it is there to come back to any time.</p>"""),

    "guide:words": ("Glossary", """<h1>Glossary</h1>
<p>Words this help uses a lot, in the order "editing, then the picture, then effects".</p>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Word</th><th>Meaning</th></tr>
<tr><td>Media</td><td>The files you edit: videos, photos, music, recordings. KiaseCut never changes them.</td></tr>
<tr><td>Project</td><td>"How a video is arranged": which media, where, what was added. Saved as a project file in a project folder.</td></tr>
<tr><td>Project folder</td><td>Everything of a project: the project file, Media (copies of the media) and Exports (exported videos).</td></tr>
<tr><td>Export</td><td>Drawing the project into a new video file.</td></tr>
<tr><td>Frame</td><td>One picture of a video.</td></tr>
<tr><td>Frame rate, fps</td><td>How many frames a second. 30 fps is 30 pictures a second.</td></tr>
<tr><td>Resolution</td><td>The size of the picture, width × height in pixels, for example 1920 × 1080.</td></tr>
<tr><td>Timeline</td><td>Where clips are arranged; the start on the left, later times to the right.</td></tr>
<tr><td>Playhead</td><td>The red line on the timeline; the preview shows the frame it is on.</td></tr>
<tr><td>Clip</td><td>A block on the timeline: a piece of video, a picture, some text or some sound.</td></tr>
<tr><td>Track</td><td>A row of the timeline. Higher picture tracks (V1, V2…) cover lower ones; the sound of the sound tracks (A1, A2…) is all added together.</td></tr>
<tr><td>Split</td><td>Cutting a clip in two at the playhead ({{key:edit.split|Ctrl+B}}).</td></tr>
<tr><td>Ripple (trim, delete)</td><td>After cutting, the later clips on the same track move up by themselves, leaving no gap ({{key:edit.trim_left_ripple|Q}}, {{key:edit.trim_right_ripple|W}}, {{key:edit.ripple_delete|Shift+Delete}}).</td></tr>
<tr><td>Preview</td><td>The panel that shows the result.</td></tr>
<tr><td>Properties</td><td>The panel listing all the settings of the selected clip.</td></tr>
<tr><td>Undo, redo</td><td>Back one step ({{key:edit.undo|Ctrl+Z}}), and forward again ({{key:edit.redo|Ctrl+Y}}).</td></tr>
<tr><td>Auto-save</td><td>The extra copy the program keeps for you every few minutes, to recover after a crash.</td></tr>
<tr><td>Keyframe</td><td>A mark saying "at this time, this value is this much"; between two keyframes the value changes over by itself. Used for fades and for moving things.</td></tr>
<tr><td>Fade in, fade out</td><td>Sound or picture coming in slowly from nothing, or going slowly away.</td></tr>
<tr><td>Effect</td><td>Something done to a clip: colour grading, blur, distortion…</td></tr>
<tr><td>Transition</td><td>How one clip changes into the next, for example by blending slowly.</td></tr>
<tr><td>Compound clip</td><td>Several clips wrapped into one clip, which can be used again in several places.</td></tr>
<tr><td>Group</td><td>A few clips tied together to move and take effects together, while staying on the timeline they are on (see [[guide:compound|Compounds and groups]]).</td></tr>
<tr><td>Mask</td><td>A shape that decides which parts of a clip are seen and which are cut away (see [[guide:masks|Masks]]).</td></tr>
<tr><td>Proxy</td><td>A small copy of a piece of media, only to make the preview smoother; exporting still uses the original (see [[guide:smooth|A choppy preview]]).</td></tr>
<tr><td>Node</td><td>A box in the node editor that does one thing; wire several together to make an effect of your own (see [[guide:nodes|What are nodes]]).</td></tr>
<tr><td>Layout</td><td>How the panels are arranged.</td></tr>
</table>
<p>Read in order from [[guide:start_what|What editing is]] and you meet these words one at a time.</p>"""),
}
