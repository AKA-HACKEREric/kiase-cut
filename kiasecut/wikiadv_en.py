"""Advanced: the English wiki's new pages of the fourth level - the same pages, with the same parts, as wikiadv.py."""

GUIDES_ADV = {
    "guide:text_anim": ("Text animators", """<h1>Text animators</h1>
<p>Ordinary keyframes move a whole text at once. <b>Text animators</b> (as in After Effects) move every letter <b>on its own</b>: flying in letter by letter, waves, random flicker. The moving styles in Basic objects ▸ Text, such as Fade up by letter, Pop in by letter and Wave, are made with them; dragging one out and looking at its settings is the quickest way to learn.</p>
<h3>An animator has two parts</h3>
<ul>
<li><b>What it does</b>: the letter's position X / Y, scale, rotation, opacity, letter spacing and blur. This is what the letters in the range turn into.</li>
<li><b>The range selector</b>: which letters, and how much. Start % and End % mark a stretch of letters, and Offset % pushes that whole stretch along; letters outside it are left alone.</li>
</ul>
<p>Animators are at the bottom of Properties ▸ Advanced text: press Add animator; a text can have up to three. The effects of two animators are added (position, rotation, spacing, blur) or multiplied (scale, opacity).</p>
<h3>Example: fading in letter by letter</h3>
<ol>
<li>Add a text and press Add animator on the Advanced text tab.</li>
<li>Set Letter opacity % to 0: the letters in the range (by default all of them) vanish. Set Letter position Y (px) to 40 too, and they sink a little.</li>
<li>With the playhead at the start of the clip, set Offset % to 0 and press ◆; a second later, change Offset % to 100.</li>
<li>Play: the range slides off the text from the left, and the letters it leaves float up and appear one after another.</li>
</ol>
<p>For softer edges (a few letters half see-through on either side), raise Smoothness %, or pick Ramp up or Smooth as the Range shape.</p>
<p align="center"><img src="shot:adv_text_anim"></p>
<h3>Range settings</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Setting</th><th>What it does</th></tr>
<tr><td>Range based on</td><td>What is counted: characters, characters excluding spaces, words, lines. Lines brings text in line by line</td></tr>
<tr><td>Range shape</td><td>How much each letter in the range gets: Square (all the same), Ramp up, Ramp down, Triangle, Round, Smooth</td></tr>
<tr><td>Smoothness %</td><td>How soft the edges of a square range are</td></tr>
<tr><td>Random order</td><td>Letters are reached in a shuffled order (another Random seed shuffles another way): random flicker, letters appearing out of order</td></tr>
<tr><td>Amount %</td><td>How strongly the whole animator works; 0 is none</td></tr>
</table>
<p>Every value can be keyframed, or moved by an LFO or an expression (see [[guide:driven|LFOs and global parameters]], [[guide:expr|Expressions]]). An LFO on Offset %, for example, is a wave that never stops.</p>"""),

    "guide:nodes_data": ("String, math and list nodes", """<h1>String, math and list nodes</h1>
<p>Nodes do not only work on pictures: they also calculate numbers, put text together and handle rows of numbers (lists). Feed the result into a text node's Text or any number socket for scoreboards, timers, automatic labels and things laid out by a rule.</p>
<p>Wires of different kinds link up: a number into a string becomes text, the string "12" into a number becomes 12, a number into a list becomes a list of one…; the rules are in [[rules|Wiring rules]]. A wire that cannot link is red, and only that effect stops.</p>
<h3>Strings</h3>
<p>Add node menu ▸ String:</p>
<ul>
<li>Putting together and taking apart: Join Strings, Slice String, Replace String, Split String, Line of String, Line Count, String Length, Find in String, Match String.</li>
<li>Changing the look: Letter case, Trim, Reverse String, Repeat String, [[node:nodes/str_pad|Pad String]] (padStart, padEnd).</li>
<li>Writing numbers and times: [[node:nodes/str_number|Number to String]] (decimal places, padding zeros, thousands separators, sign), [[node:nodes/str_time|Format Time]] (00:01:23, 1:23.45, timecode), [[node:nodes/str_format|Format String]] (each <code>{name}</code> in the template becomes a socket).</li>
<li>Animation: [[node:nodes/str_typewriter|Typewriter]], Scramble Decode. They have just a 0 to 1 Progress: keyframe it, or link an LFO or Scene Time.</li>
<li>Information: Date and Time (from a start date you set, running with the clip's time, like the clock on security footage), Name (of the project, the clip, the track), Timeline Time.</li>
</ul>
<h3>Time</h3>
<p>Add node menu ▸ Time. Two things go through the wires: a <b>time</b> (how long: seconds, or words like <code>00:01:23:15</code> or <code>1:23.45</code>; both link in) and a <b>date and time</b> (<code>2026-12-10 21:30:00</code>).</p>
<table>
<tr><th>What you want</th><th>What to use</th></tr>
<tr><td>Get a time</td><td>Scene Time, Timeline Time, [[node:nodes/time_now|System time]] (in another time zone if you like)</td></tr>
<tr><td>Seconds ↔ timecode</td><td>[[node:nodes/tc_write|Seconds to Timecode]], [[node:nodes/tc_read|Timecode to Seconds]] (drop-frame too)</td></tr>
<tr><td>Take apart, put together</td><td>[[node:nodes/tc_split|Separate Timecode]], [[node:nodes/tc_join|Combine Timecode]]; for dates [[node:nodes/time_split|Separate Time]], [[node:nodes/date_join|Combine Date]]</td></tr>
<tr><td>Add, subtract, how far apart</td><td>[[node:nodes/tc_math|Timecode Math]]; for dates [[node:nodes/date_add|Add to Date]], [[node:nodes/date_diff|Date Difference]]</td></tr>
<tr><td>Another frame rate or unit</td><td>[[node:nodes/tc_rate|Convert Frame Rate]], [[node:nodes/time_convert|Convert Time]] (milliseconds, seconds, minutes, hours, days, frames, beats)</td></tr>
<tr><td>Write it your own way</td><td>Format Time, [[node:nodes/date_format|Format Date]]</td></tr>
<tr><td>Is it time yet</td><td>[[node:nodes/time_range|Time Range]]</td></tr>
<tr><td>Week number, leap year, Unix time</td><td>[[node:nodes/date_info|Date Info]], [[node:nodes/date_unix|Seconds to Date]]</td></tr>
</table>
<h3>Example: a timer on a clip</h3>
<ol>
<li>Add a node effect to a clip and open the node editor.</li>
<li>{{key:node.add_menu|Shift+A}}: add Scene Time (Input ▸ Scene), Format Time (String) and Text (Input) nodes.</li>
<li>Link Scene Time's Seconds to Format Time's Seconds, Format Time's output to Text's Text, and Text to the output (or lay it over the picture with Mix).</li>
<li>Play: the time on the picture runs with the clip. With Format String and the template <code>Round {n}</code> instead, a number goes into a sentence.</li>
</ol>
<h3>Math</h3>
<p>Utilities ▸ Math has Math (forty operations), Integer Math (whole division, remainder, greatest common divisor…), Statistics (sum, average, largest, smallest and median of any number of inputs), Map Range, Clamp, Compare, Boolean Math and Float Curve. Utilities ▸ Points and Curves has Two Points (distance, angle, direction), Convert Coordinates (cartesian and polar, angle and direction) and Point on Curve (a point between two points, on a Bézier curve, on an arc).</p>
<h3>Lists</h3>
<p>A list is several things in order, all of one kind: numbers, strings, colours, vectors, pictures or paths. A list's socket is <b>square</b>; a list of numbers has a colour of its own, and a list of anything else takes the colour of what it holds. Add node menu ▸ List:</p>
<ul>
<li>Making a list: [[node:nodes/list_make|Make List]] (link many wires to the long socket on its left), List (type <code>1, 2, 3</code> yourself), [[node:nodes/list_range|Number Sequence]] (start, step, how many).</li>
<li>Using it: [[node:nodes/list_item|Item of List]] (it gives whatever the list holds), List Length, List Statistics (numbers only).</li>
<li>Changing it: Sort List, Join Lists, Slice List, Reverse List - they work whatever the list holds.</li>
</ul>
<p>Make List's socket takes many wires: the first linked comes first, a wire let go on a place goes in before what is there, dragging a wire's end to another place reorders, and letting it go in the empty takes it off. The kind is that of the first wire; what is linked after is converted to it, and a wire that cannot be is red. A list linked in gives every one of its items.</p>
<p>A list linked straight into a socket that takes one thing stands for its first item (a list of numbers into a string is the exception: all of it is written, "1, 2, 3"). Of a list of pictures or paths only the item taken is computed, so switching between sources this way costs no speed. Inside a [[guide:loop_zone|loop zone]], link Iteration to Item of List and each round gets a different item.</p>
<h3>Example: three lines taking turns</h3>
<ol>
<li>Add three String nodes (Input ▸ Constant) and type a line into each.</li>
<li>Add Make List and drag the three strings one by one onto the long socket on its left; the socket takes the colour of strings.</li>
<li>Add Item of List, link the list to its List and turn on its wrap option; link its output to the Text of a text node.</li>
<li>Add Scene Time and link Seconds to Item of List's item number: every second the next line shows, and after the third it starts again.</li>
</ol>
<p>Use picture or video nodes instead of the strings and link Item of List to the Output: now the picture changes every second.</p>"""),

    "guide:noise": ("Noise at a glance", """<h1>Noise at a glance</h1>
<p>Noise is the raw material of many effects: clouds, smoke, fire, water, stone, tiles, grain, shake, transitions. The node editor's Texture menu has many kinds; this page puts them side by side, so pick the one most like what you want and open it for its settings and demos.</p>
<p>They are all used the same way: with Vector unlinked they cover the whole picture; their grey output goes into a Color Ramp to colour it, into Set Alpha as a mask, or into a Mix's Factor to decide where to mix; multiplied by a small number and added to the coordinates (Vector Math → Map UV) it warps another picture. To make noise move, link the Scene Time into Evolution, Time, W or the offset.</p>
<h3>Patterns</h3>
<table cellspacing="0" cellpadding="4">
<tr><td><img src="demo:nodes_tex_truchet/0" width="150"></td><td>[[node:nodes/tex_truchet|Truchet maze]]: pipes, mazes, tiles both regular and intricate</td></tr>
</table>
<h3>Smooth noise: clouds, smoke, terrain</h3>
<table cellspacing="0" cellpadding="4">
<tr><td><img src="demo:nodes_tex_noise/0" width="150"></td><td>[[node:nodes/tex_noise|Noise Texture]]: Blender's Perlin noise: for node trees brought over from Blender</td></tr>
<tr><td><img src="demo:nodes_tex_fractal_noise/0" width="150"></td><td>[[node:nodes/tex_fractal_noise|Fractal noise]]: Value, Simplex or Perlin; turbulence like fire, ridged like lightning</td></tr>
<tr><td><img src="demo:nodes_tex_ae_fractal/0" width="150"></td><td>[[node:nodes/tex_ae_fractal|AE-style fractal noise]]: After Effects' settings; the evolution can loop without a seam</td></tr>
<tr><td><img src="demo:nodes_tex_domain_warp/0" width="150"></td><td>[[node:nodes/tex_domain_warp|Domain warp noise]]: curling marble, smoke, ink</td></tr>
<tr><td><img src="demo:nodes_tex_loop_noise/0" width="150"></td><td>[[node:nodes/tex_loop_noise|Looping simplex noise]]: animations that repeat with no seam, or pictures that tile</td></tr>
<tr><td><img src="demo:nodes_tex_wavelet/0" width="150"></td><td>[[node:nodes/tex_wavelet|Wavelet noise]]: texture that stays clear with many layers and does not shimmer small</td></tr>
<tr><td><img src="demo:nodes_tex_colored_noise/0" width="150"></td><td>[[node:nodes/tex_colored_noise|Pink / brown noise]]: randomness chosen by its spectrum; in 1D with time, a natural wobble</td></tr>
<tr><td><img src="demo:nodes_tex_gabor/0" width="150"></td><td>[[node:nodes/tex_gabor|Gabor Texture]]: streaks with a direction: hair, brushed metal</td></tr>
<tr><td><img src="demo:nodes_tex_curl/0" width="150"></td><td>[[node:nodes/tex_curl|Curl flow]]: streamlines and a flow field that swirl like a fluid</td></tr>
</table>
<h3>Cells</h3>
<table cellspacing="0" cellpadding="4">
<tr><td><img src="demo:nodes_tex_cells/0" width="150"></td><td>[[node:nodes/tex_cells|Cell noise]]: mosaic, pixel glitches, tiles</td></tr>
<tr><td><img src="demo:nodes_tex_hex/0" width="150"></td><td>[[node:nodes/tex_hex|Hex / triangle cells]]: honeycomb, hex tiles, low poly</td></tr>
<tr><td><img src="demo:nodes_tex_voronoi/0" width="150"></td><td>[[node:nodes/tex_voronoi|Voronoi Texture]]: Blender's cells: stone, bubbles</td></tr>
<tr><td><img src="demo:nodes_tex_voronoi_edge/0" width="150"></td><td>[[node:nodes/tex_voronoi_edge|Voronoi cracks]]: the cells' edges: cracks, tortoise shell</td></tr>
<tr><td><img src="demo:nodes_tex_worley/0" width="150"></td><td>[[node:nodes/tex_worley|Worley combos]]: F1, F2−F1, Crackle… another look from one menu</td></tr>
<tr><td><img src="demo:nodes_tex_points/0" width="150"></td><td>[[node:nodes/tex_points|Point scatter]]: stars, dust, snow</td></tr>
</table>
<h3>A value at every pixel: grain and dithering</h3>
<table cellspacing="0" cellpadding="4">
<tr><td><img src="demo:nodes_tex_white_noise/0" width="150"></td><td>[[node:nodes/tex_white_noise|White Noise Texture]]: completely random grain, like TV static</td></tr>
<tr><td><img src="demo:nodes_tex_blue_noise/0" width="150"></td><td>[[node:nodes/tex_blue_noise|Blue noise texture]]: the cleanest dithering, grain, dissolve transitions</td></tr>
<tr><td><img src="demo:nodes_tex_bayer/0" width="150"></td><td>[[node:nodes/tex_bayer|Bayer dither]]: the regular grid of old computers and the Game Boy</td></tr>
<tr><td><img src="demo:nodes_tex_ign/0" width="150"></td><td>[[node:nodes/tex_ign|Interleaved gradient noise]]: dithering from a one-line formula, very fast</td></tr>
</table>
<h3>Which one</h3>
<ul>
<li>Moving and looping without a seam: [[node:nodes/tex_loop_noise|Looping simplex noise]] (Loop in time), or [[node:nodes/tex_ae_fractal|AE-style fractal noise]] with Cycle evolution on.</li>
<li>Dithering, getting rid of banding: [[node:nodes/tex_blue_noise|Blue noise texture]]; a retro grid look: [[node:nodes/tex_bayer|Bayer dither]].</li>
<li>A naturally wobbling number (handheld camera, candle flicker): [[node:nodes/tex_colored_noise|Pink / brown noise]] in 1D with time linked to W.</li>
<li>Node trees brought over from Blender: the ones named as in Blender (Noise Texture, Voronoi Texture, White Noise Texture, Gabor Texture) give Blender's results.</li>
</ul>"""),

    "guide:loop_zone": ("Loop zones", """<h1>Loop zones</h1>
<p>A <b>loop zone</b> runs the nodes inside it several times: a shape copied ten times, each turned a little more; blur stacked layer on layer; a number added to round after round. It is much like Blender's Repeat Zone.</p>
<h3>Placing a loop zone</h3>
<ol>
<li>{{key:node.add_menu|Shift+A}} ▸ Utilities ▸ loop zone (in a path effect, Path ▸ Repeat too). It places two nodes at once, <b>Loop Input</b> and <b>Loop Output</b>, with a red area between them: that is the zone.</li>
<li>Link what is to be repeated to Loop Input's Input: a picture, a path, a number, a string or a list; the sockets take the colour of what is linked.</li>
<li>Set Rounds: how many times the nodes inside run.</li>
<li>Link nodes inside the red area, ending at Loop Output; link Loop Output to the nodes after it.</li>
</ol>
<h3>What the zone gives you</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Socket</th><th>What it is</th></tr>
<tr><td>Input</td><td>What is linked into Loop Input, the same every round</td></tr>
<tr><td>Previous output</td><td>What reached Loop Output in the round before. Empty in the first round (for a number, the socket's own value)</td></tr>
<tr><td>Iteration</td><td>Counted from 0</td></tr>
</table>
<p>Loop Output gives the <b>last round's</b> result. To keep every round (to draw ten shapes, say), stack Previous output with this round's result inside the zone (Add for paths, Mix for pictures) and link that to Loop Output.</p>
<h3>A different result each round</h3>
<ul>
<li><b>Index</b>: put it anywhere in the zone (no wire needed); Current is the round, Total the number of rounds. Multiply an angle by it and every round turns differently.</li>
<li><b>Random Value</b>: inside a zone it changes to a new random number each round.</li>
<li>To go along a path point by point: link Point count to Rounds and use Pick point with Index inside the zone.</li>
</ul>
<h3>Example: a ring of petals</h3>
<ol>
<li>Open a path effect (see [[guide:pathfx|Path effects: changing outlines]]), place a loop zone and set Rounds to 12.</li>
<li>Link a small ellipse shape to Input. Inside the zone, link Index × 30 (a Math node multiplying) to the angle of Rotate (vector).</li>
<li>Add stacks Previous output with the turned petal and goes to Loop Output: twelve petals in a ring.</li>
</ol>"""),

    "guide:objects3d": ("3D objects, lights, shadows and parenting", """<h1>3D objects, lights, shadows and parenting</h1>
<p>The clips in [[guide:scene3d|3D scenes and cameras]] are flat. This page is about really solid things: text and shapes with depth, cubes and spheres, imported models, and the lights that light them and the shadows they cast. All of these only work inside a 3D scene, drawn by the graphics card.</p>
<h3>Solid text and shapes</h3>
<p>Inside a 3D scene, select a text, shape or pen path clip and tick Enabled under 3D solid in the Properties panel: it gets a <b>Thickness</b>, with a <b>Bevel</b> on its edges; its front is its colour, its sides darker. That is how solid titles are made. (Masks, effects, outlines, shadows and backgrounds are not drawn on solid objects; gradient and picture fills use only their first colour.)</p>
<h3>Basic shapes and models</h3>
<ul>
<li>Basic objects ▸ 3D has Cube, Sphere, Cylinder, Cone and Ring; drag one into a scene for a solid object.</li>
<li>Import model…: pick an .obj, .gltf or .glb file (or drop the model file on the window). A copy of the model is kept in the project. A model's animation and skeleton are not read.</li>
<li>Surface picture: puts a picture or a video on the object's surface (one per face of a cube; wrapped round a sphere, cylinder, cone or ring).</li>
</ul>
<h3>Lights and materials</h3>
<p>Basic objects ▸ 3D has three lights: <b>Sun light</b> (shines one way, set by its rotation, like the sun), <b>Point light</b> (shines all round from where it is, dimmer further away) and <b>Ambient light</b> (the light all round the scene). While a light plays, the scene uses the lights; with none, it uses two built-in ones.</p>
<ul>
<li>A light's settings: colour, Strength %.</li>
<li>An object needs <b>Advanced lighting</b> ticked to be lit by the lights and to have metal and reflections: higher <b>Metallic %</b> is more like metal, lower <b>Roughness %</b> shinier, like a mirror. Without advanced lighting it costs less.</li>
</ul>
<h3>Shadows</h3>
<ol>
<li>Select a light, tick <b>Cast shadows</b>, and set Shadow density % and Shadow softness (px).</li>
<li>Solid objects and planes (pictures, videos, text) that the light reaches cast shadows and receive the shadows of others.</li>
<li>Under 3D shadows, each clip can turn off Cast or Receive: a backdrop that only receives, for example.</li>
</ol>
<p>Up to four lights cast shadows; particles neither cast nor receive.</p>
<h3>Parenting</h3>
<p>Pick another clip under Properties ▸ Transform ▸ Parent: this clip then moves, turns and scales with it (not its opacity), as in After Effects. Binding leaves it where it is on screen; after that its own position, rotation and scale are relative to the parent.</p>
<ul>
<li>To move a group of clips with something unseen: add an Empty (Basic objects ▸ Empties) as their parent and move only that.</li>
<li>It works for flat pictures too, not only in 3D; cameras and lights can be bound as well (a camera bound to a turning Empty circles round).</li>
<li>Parent and child must be on the same level (clips in a group can only be bound to clips in that group). A parent can have a parent of its own.</li>
</ul>"""),
}
