"""English of the guides of the 效果 and 節點 sections (wikidata.GUIDES); wikidata_en.py puts them together with the others."""

GUIDES_FX = {
    "guide:effects": ("Adding an effect", """<h1>Adding an effect</h1>
<p>An <b>effect</b> is processing applied to the picture: grading, blur, distortion, grain, vignette, glitches and so on. One clip can have many effects stacked on it. Each has its own parameters, which you can adjust and keyframe.</p>
<h3>Adding one</h3>
<ul>
<li>Select a clip and add an effect in the Effects panel.</li>
<li>The VFX panel on the left (Built-in) is the list of effects: drag one onto a clip to add it.</li>
<li>Filters menu ▸ Add filter clip (at playhead): puts a filter clip on the timeline.</li>
<li>Filters menu ▸ Apply to the selected clips: applies straight to the selected clips.</li>
</ul>
<h3>Adjusting</h3>
<p>With a clip selected, the Effects panel lists its effects and their parameters. Fields with a "◆" can be keyframed (see "[[guide:keyframes|Keyframes]]"). Some color fields can take a picture or video as their source instead, and some number fields have "Use mask", where the brightness of a picture decides the value at each pixel.</p>
<h3>Turning off, reordering, removing</h3>
<ul>
<li>The tick box before the effect's name: turns the effect off for now (its settings stay), to compare with and without it.</li>
<li>↑ / ↓: change the order. Effects work one after another from the top down, and a different order may give a different result.</li>
<li>✕: removes the effect.</li>
</ul>
<h3>What effects there are</h3>
<p>The "[[fx|list of effects]]" shows every built-in effect and its parameters by category. Those whose names carry [KILO] were made by the author in Blender and converted.</p>"""),

    "guide:effects_more": ("More about effects", """<h1>More about effects</h1>
<p>Effect clips, effects on the backdrop, effect presets, adjusting effects in the preview, values set by a picture, and making your own when the built-in effects are not enough.</p>
<h3>Where it applies, and how strongly</h3>
<ul>
<li><b>On a clip</b>: only processes what that clip draws.</li>
<li><b>As a filter clip of its own</b> on the timeline: processes the combined picture of <b>all the tracks below it</b>, for as long as the clip lasts.</li>
<li>Both can have a mask, and outside the mask things stay as they were. A filter clip's "Opacity" is the strength of the filter.</li>
<li>Every effect has an effect mix (0~100%, can be keyframed): its result is mixed with the original in that proportion, and 0% is the same as not applying it.</li>
</ul>
<h3>Apply to backdrop</h3>
<p>Apply to backdrop under an effect's title: the effect works not on the clip itself but on the picture <b>below</b> it, like frosted glass: the effect reads only what is inside the clip's box (past it, the box's edge pixels repeat, so nothing beside the clip bleeds in), and its result shows only within the clip's shape. Tick Hide the clip itself too and only the effect is left.</p>
<h3>Effect presets</h3>
<p>A set of effects (with their settings and keyframes) can be kept for use again: select the clip, switch the VFX panel to My Library ▸ effect presets and press Save selected clip's effects. Then drag a preset onto a clip, double-click it or right-click it to put all its effects on at once. A new Library already has some: Retro videotape, Cinematic, Dreamy glow, Old TV, Old black and white film.</p>
<h3>Adjusting effects in the preview</h3>
<p>Effects with a centre, a size or an angle (Fisheye, Swirl, Zoom blur, Lens flare, for example) have Edit handles under their title: press it and drag the effect's centre, range, angle or offset right in the preview.</p>
<h3>Values set by a picture</h3>
<ul>
<li>Some number fields have Use mask beside them: the brightness of a picture, a video or a compound sets the value at each place (the number × brightness: white is the number itself, black is 0). To make a blur stronger only in the lower half of the picture, for example.</li>
<li>Some colour fields can take their colour from a picture, a video or a compound instead of one fixed colour: each place uses that picture's colour there.</li>
</ul>
<h3>Making your own</h3>
<ul>
<li>If you know a little GLSL: write a filter file and put it in the Library, and it appears in the list of effects. See "[[format|How to write a filter]]".</li>
<li>If you would rather not write code: build effects from nodes. See the "[[sec:nodes|Nodes]]" section.</li>
<li>Make a node group in Blender's compositor and convert it into a filter file to bring it in (see the last part of "[[format|How to write a filter]]").</li>
</ul>"""),

    "guide:keyframes": ("Your first animation: keyframes", """<h1>Your first animation: keyframes</h1>
<p>Keyframes make a value change over time: set a value at two moments and the frames in between change gradually by themselves. Position, scale, rotation, opacity, effects' number settings, colours, and the size and colours of built-in assets can mostly all be keyframed.</p>
<h3>A first animation: text sliding in from the left</h3>
<ol>
<li>Press {{key:edit.text|Ctrl+T}} to add text, double-click it in the preview and change the words to Hello. New text starts at the playhead, so the playhead is at its start now.</li>
<li>In the Properties panel's Transform tab set Position X to −2 (0 is the middle of the picture, −1 its left edge, so −2 is outside it) and press the <b>◆</b> beside it. An orange diamond appears on the clip in the timeline: that is the keyframe.</li>
<li>Press {{key:play.forward_second|Shift+→}} twice to move the playhead 2 seconds on.</li>
<li>Set Position X to 0. A value that already has keyframes gets a new one at the playhead by itself when changed; no need to press ◆.</li>
<li>Press {{key:play.start|Home}} to go back to the start and {{key:play.toggle|Space}} to play: the text slides from the left into the middle.</li>
</ol>
<p align="center"><img src="shot:basic_keyframes"></p>
<p align="center"><img src="shot:basic_keyframes_timeline"></p>
<p>Dragging the clip in the preview works the same way: for keyframed values, dragging adds or changes the keyframe at the playhead.</p>
<h3>What the ◆ shows</h3>
<ul>
<li>◆ filled: the playhead is on one of this value's keyframes; pressing it now <b>removes</b> that keyframe.</li>
<li>Not filled: pressing it adds a keyframe at the playhead with the value as it is.</li>
<li>Changing a value without keyframes changes it for the whole clip; it only starts changing over time after the first ◆.</li>
</ul>
<h3>Seeing and moving them on the timeline</h3>
<ul>
<li>The selected clip's keyframes show as orange diamonds. Drag them left and right to change their time (keyframes at the same time move together, and they snap to frames, the playhead, other clips' starts and ends and keyframes); click one to jump there.</li>
<li>{{key:play.prev_key|Alt+←}} / {{key:play.next_key|Alt+→}} jump to the previous or next keyframe.</li>
<li>The volume line of a sound clip is keyframes too: drag its points to change the volume or time; Alt+drag the line to raise or lower the whole of it.</li>
</ul>
<h3>How values change in between</h3>
<ul>
<li>Numbers and colors change gradually between keyframes; colors are blended.</li>
<li>Values that cannot change gradually, such as tick boxes, menus, text and pictures, stay until the next keyframe.</li>
<li>Switches can be keyframed too: Enable mask, an effect's own on/off, Apply to backdrop, Hide the clip itself, Flip, a followed path's turn / loop / reverse, a group's "Bottom object is the mask" and the boxes under it, effects passing through a compound clip, a camera's and a solid's Enable, Advanced lighting, light and 3D shadows, and a sound effect's on/off. Press ◆ first to keep whether it is on now, then go to where it should change and click the box.</li>
<li>Adjust the pace of the change (ease in and out, bounce and so on) in the "Keyframe curves" panel. The curve editor works like the timeline: the wheel scrolls up and down, Ctrl+wheel zooms, and middle-drag moves.</li>
</ul>
<h3>More</h3>
<ul>
<li>With several clips selected, changing a value or adding a keyframe applies to all of them.</li>
<li>Effect parameters work the same way: number and color fields in the Effects panel have a ◆, and the ◆ beside an effect's name is for switching the whole effect on and off. Curve and gradient fields themselves cannot be keyframed.</li>
<li>The Global parameters panel holds parameters you define yourself, which can be bound to the parameters of several clips and adjusted together.</li>
</ul>
<h3>Try it yourself</h3>
<ol>
<li>Make a picture grow from scale 0 to 1 (its own size).</li>
<li>Make the text fade out over its last second (Opacity % in the Look tab).</li>
<li>Drag the second diamond on the timeline to the left and watch the animation get faster.</li>
</ol>"""),

    "guide:driven": ("LFOs and global parameters", """<h1>LFOs and global parameters</h1>
<h3>LFO</h3>
<p>Right-click a number field ▸ LFO… to make it swing back and forth following a waveform. While the window is open, the preview follows everything you change; press ▶ or Space to play as you adjust. The line on the waveform picture is the playhead. "Cancel" puts everything back.</p>
<p>The quickest way is to press "Choose a preset…" at the top (Breathing, Sway, Shake, Flicker, Heartbeat…) and then change "Amplitude" to decide how far it swings. A preset does not touch the amplitude or the offset. Keep one of your own with "Save as my preset…".</p>
<p>You can set several clips at once:</p>
<ul>
<li>"--" in the window means the selected clips differ in that item.</li>
<li>Items you have not touched keep each clip's own value.</li>
<li>"Fade in" makes the size of the swing grow gradually to full; "Time fade in" speeds the swing up gradually from the "Starting speed" to full speed. "Fade out" and "Time fade out" do the reverse at the end of the clip; with a "Hold at the end" they finish before it begins, and nothing moves during the hold.</li>
<li>"Smoothing" turns the edges of a square wave into slopes and lets "Random" glide to its new value instead of jumping.</li>
<li>The preview at the bottom of the window works like the timeline: the wheel moves sideways, Ctrl+wheel (or Ctrl+middle-drag) zooms time, middle-drag moves (it glides a little after you let go, following the [[set:general/inertia_mode|glide settings in Settings]]), and double-click returns to the default.</li>
</ul>
<p><b>On the beat</b>: choose "Beats (beats per cycle)" as the unit of "Speed", then fill in the BPM and how many beats a swing takes ("Common lengths" has 1/4 beat to 16 beats). When the timeline has a sound with BPM alignment on (see [[guide:beats|Beat alignment]]), press "Follow a sound clip…" and choose it: the BPM is filled in, and the swing starts on its beats. When that sound's BPM, place, trim or speed is changed later, or this clip is moved, the LFO is updated by itself; typing a BPM of your own stops it, and when the sound is deleted the last BPM stays. In a sound with tempo changes it is the BPM of the stretch the LFO starts in. An LFO node in a VFX Node that several clips share only takes the numbers of the moment.</p>
<p><b>Copy and paste</b>: right-click a number that has an LFO ▸ Copy LFO, then right-click another number, or one of another clip ▸ Paste LFO. It then swings about that number's own value, with the amplitude converted by the ranges of the two fields. The right-click menus of global parameters and LFO nodes have it too.</p>
<p><b>Controlled by global parameters</b>: when there are global parameters, the window can multiply the amplitude or the speed by one of them. For example, set "Amplitude ×" of several clips to <code>power</code>, and changing <code>power</code> alone makes them all swing more or less; keyframe it, and the swing builds up or dies down gradually. "Speed ×" only takes parameters with a value or keyframes of their own.</p>
<h3>Global parameters</h3>
<p>In the Global parameters panel (Tools menu ▸ Global parameters), press "+ Add parameter", choose a type and give it a name. Every type can be keyframed on the timeline with ◆; switches, menus, text and fonts change at the next keyframe, and the others change gradually. Numbers and integers can also use expressions and LFOs.</p>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Type</th><th>Value read in expressions</th><th>Where "right-click ▸ Bind to a global parameter" can bind it</th></tr>
<tr><td>Number, integer</td><td>A number (integers are rounded)</td><td>Number fields of clips and filters (through a mapping)</td></tr>
<tr><td>Switch</td><td>true / false</td><td>A filter's on / off and tick boxes, a component's tick box parameters; also numbers, through a mapping</td></tr>
<tr><td>Menu</td><td>The number of the option (from 0)</td><td>A filter's menus (matched by option name first, then by order), text content (shows the option's name); also numbers, through a mapping</td></tr>
<tr><td>2D and 3D vector</td><td><code>name[0]</code>, <code>name[1]</code>, <code>name[2]</code></td><td>A filter's vector of the same length; a number field can take one component</td></tr>
<tr><td>Color</td><td><code>name[0]</code>～<code>name[3]</code> (red, green, blue, opacity, 0–1)</td><td>The colors of text, outlines, shadows and backgrounds, of shapes, of filters, and a component's color parameters</td></tr>
<tr><td>Text</td><td>A string</td><td>Text content, a component's text parameters, string parameters of node effects</td></tr>
<tr><td>Font</td><td>The path of the font file</td><td>The font of text, font parameters of node effects</td></tr>
</table>
<p>A bound color, text, font, switch, menu or vector field gets an orange frame. The field still shows the clip's own value while the picture uses the global parameter's; right-click ▸ Unbind global parameter to go back to the clip's own.</p>
<h3>Following sound (peak to value)</h3>
<p>Press ♪ on a number global parameter to make it follow the loudness of some sound, giving 0～1. Then bind it to picture or sound parameters like any other global parameter; to change the range use a mapping or an expression (<b>input</b> is the 0～1 value).</p>
<ul>
<li>At the top choose a timeline (or compound) and a track, bus or the Master in it. What is heard is the sound after effects, fader and pan.</li>
<li>Drag a box on the spectrum: left to right is the band, and the box's bottom edge is a loudness of 0, the top 1. The loudest frequency inside the box is what is measured. You can drag the four sides or the whole box; dragging outside it draws a new one.</li>
<li>Below is the curve of the value over time; click or drag to move to another time, and use the wheel to go back and forth. "Attack" and "Release" are how long the value takes to rise and fall.</li>
<li>You can play with the window open (the play button at the bottom left, or Space), and the cursor and value follow. Normally you hear the whole project; tick "Hear only the measured sound" to play only the measured channel, between the box's left and right edges (mixed to mono; a muted track is heard here too). What you hear changes as you drag the box. The top and bottom edges only decide the value and do not change the volume you hear. Closing the window puts things back.</li>
<li>The measured channel is measured even when <b>muted</b> (you can keep a kick drum track just for triggering), and solo makes no difference. Other tracks sent into it still follow their own mute settings.</li>
<li>The whole sound is analyzed before it is used, so jumping to any time, exporting just a part and rendering from the command line all give the same values. After the sound changes it is analyzed again in the background, and the old values are used until it is done. A long project makes you wait a little the first time.</li>
<li>Sound effects can follow it too (ducking the bass when the kick drum hits, for example), but what it listens to must not use its own value in turn; such a binding is refused.</li>
<li>When the source is inside a compound, values are read at the current timeline's time and do not follow where that clip sits, or how fast it plays, outside.</li>
</ul>
<p>If the value is only for a <b>node effect</b>, or you want to draw the waveform or spectrum, you need no global parameter: see "[[guide:sound_nodes|Make pictures follow sound]]".</p>
<h3>Mappings (global parameters)</h3>
<p>A parameter in the Global parameters panel (Tools menu ▸ Global parameters) can be turned into another range or another curve with a "mapping" and then bound to clips' parameters. There are several kinds of mapping; "JavaScript" is one where you write the expression:</p>
<ul>
<li>For the syntax and functions see "[[guide:expr|Expressions]]". <b>input</b> is the parameter's value, <b>t</b> is the position from 0 to 1, and <b>lo</b> and <b>hi</b> are this number's minimum and maximum. You can also write other global parameters' names directly.</li>
<li><b>curve(x)</b> reads the curve lower in the same window (x is 0–1).</li>
<li>Examples: <code>lerp(lo, hi, t * t)</code>, <code>t &gt; 0.5 ? hi : lo</code>, <code>lerp(lo, hi, curve(t))</code>.</li>
</ul>
<h3>Font replacement</h3>
<p>When this computer lacks a font the project uses, the text is shown in the default font for now and the font replacement window appears. You can just close it and set this up later from Edit ▸ Font replacement….</p>"""),

    "guide:expr": ("Expressions", """<h1>Expressions</h1>
<p>An expression is a small line of arithmetic that lets a number <b>work itself out</b>, instead of being fixed or keyframed point by point. It is written like JavaScript or an After Effects expression, but it is a single line, with no variables to declare and no loops.</p>
<h3>What it is for</h3>
<ul>
<li>Keeping something moving without lots of keyframes: <code>value + wiggle(2, 30)</code> shakes the keyframed position twice a second, by up to 30.</li>
<li>Making a number follow another value: a global parameter times 2 plus a bit becomes a clip's scale.</li>
<li>Regular changes: <code>100 * Math.abs(Math.sin(time))</code> makes the opacity keep pulsing.</li>
<li>Conditions: <code>input &gt; 0.5 ? 1 : 0</code> is fully on above one half, otherwise off.</li>
</ul>
<h3>Where to use it</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Where</th><th>How to open it</th><th>Names you can use</th></tr>
<tr><td>A clip's own numbers (position, scale, rotation, 3D, opacity, shadow, progress along a path, texts and text animators, mask, volume, a shape's, camera's, light's and 3D solid's numbers, an effect's mix and mask)</td><td>Right-click the field ▸ Custom expression…</td><td><b>value</b>: the number's own value (what the keyframes give); <b>time</b>: seconds within the clip; <b>progress</b>: 0–1; <b>duration</b>: the clip's length in seconds; and global parameters' names</td></tr>
<tr><td>A sound effect's parameters; the faders, pans and sends of tracks, buses and the Master</td><td>Right-click the parameter, the mixer's fader or pan, a line's knob, or an automation lane on the timeline</td><td><b>value</b>: its own value (faders and sends in dB, pan −100 to 100); <b>time</b>: seconds (from the clip's start for a clip's effects, else from the timeline's); and global parameters' names</td></tr>
<tr><td>Global parameters</td><td>The expression button beside the parameter in the Global parameters panel</td><td><b>input</b>: the parameter's own value; <b>time</b>: the timeline's seconds; other global parameters' names (they must not loop back and read this one)</td></tr>
<tr><td>A component's number parameters, mappings</td><td>Right-click the parameter ▸ Make a component parameter / mapping</td><td><b>input</b>, <b>time</b>, <b>progress</b>, <b>duration</b>; mappings also have <b>t</b> (the position, 0–1), <b>lo</b> and <b>hi</b> (the number's minimum and maximum)</td></tr>
</table>
<p>A wrong expression does not break the picture: the window tells you where it is wrong, and if you apply it the number keeps its own value. The window shows the results for a few sample values as you type.</p>
<h3>Syntax</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Kind</th><th>You can write</th></tr>
<tr><td>Numbers and constants</td><td><code>3</code>, <code>0.5</code>, <code>1e3</code>, <code>pi</code>, <code>e</code>, <code>true</code>, <code>false</code></td></tr>
<tr><td>Arithmetic</td><td><code>+ - * / % **</code> (<code>**</code> is power)</td></tr>
<tr><td>Comparison</td><td><code>&lt; &lt;= &gt; &gt;= == !=</code></td></tr>
<tr><td>Logic</td><td><code>&amp;&amp;</code> (and), <code>||</code> (or), <code>!</code> (not)</td></tr>
<tr><td>Condition</td><td><code>condition ? yes : no</code>, which can be chained</td></tr>
<tr><td>Brackets</td><td><code>( )</code>; the order of operations is as in ordinary maths</td></tr>
</table>
<h3>Functions</h3>
<p>You may also put <code>Math.</code> before a function (<code>Math.sin(x)</code> is the same as <code>sin(x)</code>).</p>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Function</th><th>What it does</th></tr>
<tr><td>sin cos tan asin acos atan atan2</td><td>Trigonometry (radians); degrees(x) converts to degrees and radians(x) to radians</td></tr>
<tr><td>sqrt abs pow exp log log2 log10 hypot</td><td>Square root, absolute value, power, exponential, logarithms, hypotenuse</td></tr>
<tr><td>floor ceil round trunc sign fract</td><td>Round down, round up, round to nearest, integer part, sign, fractional part</td></tr>
<tr><td>min max</td><td>Minimum, maximum</td></tr>
<tr><td>clamp(x, low, high)</td><td>Holds x between low and high</td></tr>
<tr><td>lerp(a, b, t) (or mix)</td><td>From a to b, with t from 0 to 1: <code>lerp(0, 100, 0.25)</code> is 25</td></tr>
<tr><td>smoothstep(low, high, x)</td><td>As x goes from low to high, the result goes smoothly from 0 to 1</td></tr>
<tr><td>step(edge, x)</td><td>1 once x reaches the edge, 0 before it</td></tr>
<tr><td>mod(x, m)</td><td>The remainder, never negative (for loops)</td></tr>
<tr><td>remap(x, a, b, c, d)</td><td>Moves x from the range a–b to the range c–d</td></tr>
<tr><td>cubicBezier(x1, y1, x2, y2, x)</td><td>CSS's cubic-bezier easing; x is 0–1, and so is the result</td></tr>
<tr><td>noise(x)</td><td>Smooth randomness, between −1 and 1</td></tr>
<tr><td>random(seed)</td><td>The same seed always gives the same value from 0 to 1</td></tr>
<tr><td>wiggle(times/second, amount, seed)</td><td>Shaking: roughly how often it changes each second and how far it strays at most. Needs time</td></tr>
<tr><td>lfo(times/second, amount, "wave", phase)</td><td>Swings back and forth along a wave. The wave is sine, triangle, saw, square, random or noise (sine when left out); the phase is in degrees. Needs time</td></tr>
<tr><td>curve(x)</td><td>(In mappings) reads the curve lower in the mapping window; x is 0–1</td></tr>
</table>
<h3>Some examples</h3>
<ul>
<li><code>value + wiggle(2, 30)</code>: the original value shakes up and down.</li>
<li><code>value + lfo(2, 30, "square")</code>: jumps up and down twice a second, 30 either way.</li>
<li><code>100 * Math.abs(Math.sin(time * 3))</code>: opacity pulses between 0 and 100.</li>
<li><code>clamp(value * 2, 0, 100)</code>: twice the original value, but no more than 100.</li>
<li><code>progress &lt; 0.5 ? 0 : 100</code>: appears halfway through the clip.</li>
<li><code>lerp(lo, hi, cubicBezier(0.42, 0, 0.58, 1, t))</code>: in a mapping, goes from lo to hi along an easing curve.</li>
</ul>
<p>For how to use global parameters, mappings and LFOs, see "[[guide:driven|LFOs and global parameters]]".</p>"""),

    "guide:nodes": ("What are nodes", """<h1>What are nodes</h1>
<p>A node effect is a kind of effect: instead of picking a ready-made one from the list, you build it from nodes yourself. (For what effects are, see "[[sec:fx|Effects]]".)</p>
<p>A node is a small machine: some things come in on one side (inputs), it does one job, and the result goes out the other side (outputs). Wire many small machines together and you have a complex effect.
This is called working <b>node-based</b>; Blender's compositor and Shader editor work this way, and KiaseCut's node editor is modeled on Blender's compositor.</p>
<h3>Why use nodes</h3>
<ul>
<li>Ordinary effects run one after another in a straight line; nodes can <b>split and join again</b>: blur a picture on one side, keep it as it is on the other, and mix the two with a mask.</li>
<li>Every step is visible: the result of any node can be previewed.</li>
<li>A combination you have made can be saved, or given parameters and used like a new effect.</li>
</ul>
<h3>The parts of a node</h3>
<ul>
<li><b>Title</b>: the node's name; drag it to move the node.</li>
<li><b>Input sockets</b> (dots on the left): take things in from other nodes.</li>
<li><b>Output sockets</b> (dots on the right): send the result out; many wires can start from one.</li>
<li><b>Fields</b> (numbers, tick boxes, colors, menus): the node's own settings. Fields have sockets beside them too, and once wired the wire decides the field.</li>
</ul>
<h3>What flows through</h3>
<p>What flows along a wire is always a <b>picture</b>. Colors, numbers and masks are different readings of a picture: a number is a grayscale picture (its brightness), a mask is a grayscale picture, and a vector is a picture that stores X, Y and Z in red, green and blue.
The color of a dot tells you what kind of data it is (see "[[types|Data types]]"), and its shape tells you whether it is one value for the whole picture (circle) or one per pixel (diamond). The details of wiring are in "[[rules|Wiring rules]]".</p>
<h3>How a node effect is put together</h3>
<ul>
<li>The "<b>Input</b>" node: the clip's picture as the effect receives it, where the graph starts.</li>
<li>In between: the nodes you wire in.</li>
<li>The "<b>Output</b>" node: the graph's result, which is how the clip looks in the end.</li>
</ul>
<p>A new node effect only has Input wired straight to Output and changes nothing. Add nodes in between and the picture starts to change.</p>"""),

    "guide:pathfx": ("Path effects: changing the outline", """<h1>Path effects: changing the outline</h1>
<p>A <b>path effect</b> is a node effect that holds path nodes only: it changes the <b>outline</b> of the clip, not the pixels of its picture. Shape, pen path, text and SVG picture clips have one; pictures and videos have no outline, so they do not show it.</p>
<h3>How to use it</h3>
<ol>
<li>Select a shape (or text, SVG) clip and open the Effects panel. It has two buttons: Visual (the usual filters) and Path (path effects).</li>
<li>Switch to Path, press Add effect ▸ Path effect, then Open node editor.</li>
<li>In the editor the Input gives the clip's own outline and what goes into the Output replaces it. Put path nodes in between (Wave, Round, Iterate, Loop…) and the shape changes.</li>
</ol>
<h3>Sharing one between shapes</h3>
<ul>
<li>Press Save as VFX Node… on the path effect's card and it becomes a VFX Node of the project, listed in the VFX panel ▸ Project ▸ Path. Edit one and every clip that uses it changes, while each clip keeps its own parameter values; to give a clip its own copy, press "Make local" in the node editor.</li>
<li>To put it on another clip, drag it there from the panel, press "Apply to the selected clips", or use Add effect ▸ Path effect (VFX Node) on the Path side of the Effects panel.</li>
<li>Videos, photos and empty places on the timeline cannot have one. With several clips selected, those with an outline get it and the status bar says how many did not.</li>
<li>A group made inside a path effect is a path VFX Node too. The node editor's Add menu ▸ VFX Node lists only the groups that work in that kind of graph.</li>
</ul>
<h3>How it differs from a visual node effect</h3>
<ul>
<li>The path nodes in a visual node graph still work as before: they draw new outlines there, which then go on as a picture.</li>
<li>A path effect changes the clip's own outline; the clip stays a shape (visual effects and masks still apply).</li>
<li>Each outline keeps its own colours; the clip's fill and stroke are used only where an outline has none.</li>
</ul>
<h3>Which path nodes there are</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Add node menu ▸ Path</th><th>For example</th></tr>
<tr><td>Combine</td><td>Add (stack several outlines), Boolean</td></tr>
<tr><td>Transform</td><td>Move, Rotate, Scale, Mirror</td></tr>
<tr><td>Points and measuring</td><td>Trim path (take a stretch, for "drawing on" animation), Points along path, Measure path (length, area as numbers), Points in area, Instance on points</td></tr>
<tr><td>Look and outline</td><td>Set look, Gradient line, Taper, Offset path, Outline to shape, Round corners, Multiple outlines</td></tr>
<tr><td>Deform</td><td>Move points, Wave, Noise displace, Twist, Bulge / pinch, Bend along path</td></tr>
<tr><td>Per piece</td><td>Stagger (text coming in letter by letter), Random per piece</td></tr>
<tr><td>Repeat</td><td>Array, loop zones (see [[guide:loop_zone|Loop zones]]), Iterate (copies of copies, fractals)</td></tr>
</table>
<p>Each node's use and sockets are under Path in the [[nodes|Node reference]].</p>
<h3>More</h3>
<ul>
<li>With a Move points node selected, every point of the outline has a handle to drag in the preview.</li>
<li>Right-click a node ▸ Convert to path clip turns what it makes now into real path clips.</li>
<li>The Add menu lists path, math, vector, level and reroute nodes only; colour, filter and the like are not here.</li>
</ul>
"""),
    "guide:first": ("Your first node effect", """<h1>Your first node effect</h1>
<p>Follow along once and you will have it. First put a picture or video clip on the timeline.</p>
<h3>1. Add a node effect</h3>
<ol>
<li>Select the clip on the timeline.</li>
<li>Effects panel ▸ Add effect ▸ <b>Node effect (built in the node editor)</b>. If the project already has VFX Nodes, the menu has "New VFX Node" (an empty one) at the top, and the existing VFX Nodes below a separator.</li>
<li>Open the Nodes panel (it is in the Window menu; by default it is beside the timeline). You will see Input wired straight to Output.</li>
</ol>
<h3>2. Add a blur</h3>
<ol>
<li><b>Right-click</b> empty space (or press {{key:node.add_menu|Shift+A}}) for the add node menu and choose Filter ▸ Blur ▸ [[node:blur|Blur]]. There is a search field at the top, so you can also just type.</li>
<li>Drag the node onto the wire between Input and Output and let go: it inserts itself into the wire.</li>
<li>Change the blur's size and the preview shows it at once.</li>
</ol>
<h3>3. Blur only part of it</h3>
<p>To blur just the edges and keep the middle sharp:</p>
<ol>
<li>Wire Input to both Blur and the Image of [[node:nodes/mix|Mix]].</li>
<li>Wire Blur to Mix's B.</li>
<li>Add a [[node:nodes/rounded_square_mask|Rounded Square Mask]] and wire it to Mix's Factor. Inside the mask it is 1 (uses B, the blurred one) and outside 0 (uses the original). For the other way round, add an [[node:invert|Invert]] after the mask.</li>
<li>Wire Mix to Output.</li>
</ol>
<p>It looks like this when wired:</p>
<img src="diagram:blur_mask" width="660" height="250">
<h3>4. Look at results along the way</h3>
<p>Ctrl+Shift+click a node and the preview shows that node's result (click again for its next output, and finally back to the effect's result). It is very useful for checking what a mask really looks like. Press the "Thumbnails" button and each node shows its output picture under it.</p>
<h3>5. Put parameters in the Effects panel</h3>
<p>To adjust and keyframe the blur size in the Effects panel without going into the node editor each time:</p>
<ol>
<li>Drag from the empty socket of the "Parameter input" node beside Input (add one if there is none) to the socket of Blur's size field.</li>
<li>The field becomes a parameter of the effect itself, shown in the Effects panel. Press {{key:node.panel|N}} to open the parameter panel on the right, where you can change its name, range and default.</li>
</ol>
<h3>6. Save it</h3>
<ul>
<li>"Save as preset" saves the whole node effect into the Library's effect presets, so other projects can use it too.</li>
<li>Within a project a node effect is a "VFX Node": many clips share one node graph, so a change in one place changes them all, while each clip keeps its own parameter values. To give this clip its own copy, press "Make local".</li>
<li>The node editor has tabs along the top, like the timeline's: one per node graph you have opened (a VFX Node, or a clip's own node effect). The × only hides the tab; the graph stays. The + lists "New VFX Node" first, then the project's VFX Nodes. Switching tabs selects a clip that uses the graph (it must be on the timeline or compound that is open), and each tab remembers its own position, zoom and selection. Double-click the tab of a VFX Node (or right-click ▸ Rename…) to rename the whole VFX Node in place; it is one undo step.</li>
</ul>
<p>For everything the node editor can do, see "[[guide:editor|Using the node editor]]".</p>"""),

    "guide:sound_nodes": ("Make pictures follow sound", """<h1>Make pictures follow sound</h1>
<p>A node effect can use a track's sound directly: make the picture flash with the kick drum, draw the waveform or spectrum, or have other nodes act on the spectrum. Read "[[guide:first|Your first node effect]]" before this page.</p>
<p>To make things <b>outside a node graph</b> follow sound (a clip's position or opacity, ordinary filters, sound effects), use the ♪ of global parameters; see "[[guide:driven|LFOs and global parameters]]".</p>
<h3>The sound nodes</h3>
<p>They are all under "Sound" in the add node menu. A sound wire only goes from a Sound source into the Sound socket of the nodes below (possibly through Reroutes); it cannot go into a picture or number socket. Pull a sound wire into empty space and the menu lists only the nodes it can connect to.</p>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Node</th><th>What it gives</th></tr>
<tr><td>Sound source</td><td>The sound of a track, bus or the Master</td></tr>
<tr><td>Level → value</td><td>The loudness inside a box on the spectrum, as a value from 0～1</td></tr>
<tr><td>Waveform</td><td>The waveform at this moment, as a picture with a transparent background</td></tr>
<tr><td>Spectrum</td><td>The spectrum as bars or a curve, a picture with a transparent background</td></tr>
<tr><td>Spectrum data</td><td>A grayscale picture: low frequencies on the left, high on the right, brightness is loudness</td></tr>
</table>
<h3>Flash with the kick drum</h3>
<ol>
<li>Add a "Sound source" and choose on the node the timeline and channel to listen to (the kick drum track, say).</li>
<li>Pull a wire from its output into empty space and choose "Level → value".</li>
<li>Play to where the kick drum sounds and <b>drag a box</b> on the node's spectrum around the low end: left to right is the band, and the box's bottom edge is a loudness of 0, the top 1. You can drag the four sides or the whole box. The node shows the value at the playhead.</li>
<li>Put an "Exposure" node between Input and Output, and wire "Level → value" into its Exposure.</li>
</ol>
<img src="diagram:sound_flash" width="660" height="230">
<ul>
<li><b>Attack</b> and <b>release</b> are how many seconds the value takes to rise and fall. If the flashing is too jittery, lengthen the release.</li>
<li>You can also open "Box values" and type the band and the top and bottom edges as numbers.</li>
</ul>
<h3>Change to another range</h3>
<p>0～1 is often too small: a blur size, for example, is in pixels. Put a "Map Range" in between, set "To min" and "To max" to the range you want (0 to 40, say), and wire it to the blur's "Size X". For squaring or reversing (1 − value) and the like, use "Math".</p>
<h3>Draw the sound</h3>
<p>Wire "Sound source" into "Waveform" or "Spectrum", wire the output to the "Foreground" of "Alpha Over", and wire the original picture to "Background".</p>
<img src="diagram:sound_picture" width="660" height="230">
<ul>
<li>Position and size work as for shape nodes: change the placement fields on the node, or press "Edit placement" in the Effects panel and drag on the preview.</li>
<li>They output ordinary pictures, so you can add glare, distortion or mixing after them.</li>
<li>The height of a <b>waveform</b>'s box is full scale (0 dB), so quiet sound draws short; make the height larger. The shorter the "Duration", the finer the waveform you see.</li>
<li>The number of bars of a <b>spectrum</b> follows from the box's width, the bar width and the gap. If it all looks too short or too full, change "Lowest dB" and "Highest dB".</li>
</ul>
<h3>Make your own graphics from spectrum data</h3>
<p>"Spectrum data" is a grayscale picture covering the whole clip: "Lowest Hz" is on the left and "Highest Hz" on the right; each column's brightness is how loud that frequency is now, and every row is the same.</p>
<ul>
<li>Into the "Exposure" of Exposure: each column of the picture brightens with one frequency.</li>
<li>Into the "Factor" of Mix: between two pictures, each column mixes by the loudness of its own frequency.</li>
<li>Only <b>diamond</b> sockets (with or without a dot in the middle) read each pixel's own point. A <b>circle</b> socket reads just the exact middle of the picture for the whole node, so wiring spectrum data to it only hears the middle frequency; when you just want one value, "Level → value" is clearer.</li>
</ul>
<h3>A different source for each clip</h3>
<p>When one VFX Node serves many clips, they all listen by default to what is chosen on the "Sound source" node. To let each clip choose its own, add a "Parameter input" and drag it to the "Source" socket of the Sound source node (or drag a wire out of that socket and add a Parameter input). The Effects panel then gets a "Sound source" menu, which each clip stores for itself; it cannot be keyframed.</p>
<h3>What is heard, and when it is ready</h3>
<ul>
<li>What is heard is the channel's sound after effects, fader and pan. Its own <b>mute</b> and solo do not count, so you can keep a muted track just for triggering; other tracks sent into a bus still follow their own mute settings.</li>
<li>The sound is mixed left and right into <b>mono</b>, so waveforms and spectra show no difference between the sides.</li>
<li>Sound is analyzed in the background first. Until it is done the value is 0 and pictures look like silence; after changing the box or the source, the old values are used for now. So jumping to any time, exporting just a part and rendering from the command line all give the same result.</li>
<li>Exporting waits for the analysis to finish. When a source in use cannot be found (the track was deleted, or the effect moved to another project), the node shows "(no longer there)" and the export stops and says why; just choose the source again. On the command line, adding <code>--allow-errors</code> carries on treating it as silence.</li>
<li>The sound read is that at "the clip's position on its own level + time within the clip". When the source is in a compound and the clip reading it is outside, it does not follow where that compound sits, or how fast it plays, outside.</li>
</ul>"""),

    "guide:editor": ("Using the node editor", """<h1>Using the node editor</h1>
<p>For the general habits of the middle button, the wheel and Ctrl / Shift / Alt, see "[[guide:controls|Controls at a glance]]"; this page only covers what is particular to the node editor.</p>
<h3>Mouse</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Action</th><th>Result</th></tr>
<tr><td>Right-click (empty space)</td><td>The add node menu, with a search field; {{key:node.add_menu|Shift+A}} works too</td></tr>
<tr><td>Right-click (on a node)</td><td>The node menu: rename, duplicate, disable, group, add frame, delete… (a node already in the selection acts on the whole selection)</td></tr>
<tr><td>Double-click a node's title</td><td>Renames it in place (Enter keeps, Esc cancels); double-click elsewhere on a group to enter it</td></tr>
<tr><td>Drag from an output dot to an input dot</td><td>Wires them; you can also drag from the input to the output</td></tr>
<tr><td>Drag a connected input dot</td><td>"Picks up" the wire to connect it to another input</td></tr>
<tr><td>Pull a wire into empty space</td><td>The add node menu appears, and the new node is wired up</td></tr>
<tr><td>Drag a node onto a wire and let go</td><td>The node is inserted into the wire</td></tr>
<tr><td>Ctrl+right-drag across wires</td><td>Cuts them</td></tr>
<tr><td>Shift+right-drag across wires</td><td>Adds reroutes on them</td></tr>
<tr><td>Ctrl+Shift+click a node</td><td>The preview shows that node (click again for the next output, and finally back to the effect's result)</td></tr>
<tr><td>Middle-drag</td><td>Moves the view; the wheel zooms</td></tr>
<tr><td>Drag a node's right edge</td><td>Changes the node's width</td></tr>
<tr><td>Drag a picture or video in from the project's media</td><td>Becomes a picture or video source node</td></tr>
</table>
<h3>Keyboard</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Key</th><th>Result</th></tr>
<tr><td>{{key:node.select_all|A}}</td><td>Select all</td></tr>
<tr><td>{{key:node.deselect|Ctrl+D}}, Esc</td><td>Deselect (Esc: while pulling a wire it cancels that wire; with nothing selected it leaves the current group)</td></tr>
<tr><td>{{key:node.delete|X}}, {{key:node.delete|Delete}}</td><td>Delete the selected nodes</td></tr>
<tr><td>{{key:node.dissolve|Ctrl+X}}</td><td>Delete but join the wires before and after (dissolve)</td></tr>
<tr><td>{{key:node.duplicate|Shift+D}}</td><td>Duplicate the selected nodes</td></tr>
<tr><td>{{key:node.copy|Ctrl+C}}, {{key:node.paste|Ctrl+V}}</td><td>Copy, paste</td></tr>
<tr><td>{{key:node.grab|G}}</td><td>Grab: the selected nodes follow the cursor; click or Enter to drop, Esc to cancel</td></tr>
<tr><td>{{key:node.mute|M}}</td><td>Mute (filter nodes only): the node is not computed, and the picture on its main input passes through</td></tr>
<tr><td>{{key:node.collapse|H}}</td><td>Collapse / expand: the node keeps only its outputs, its main inputs (picture, sound, text, A and B…) and linked inputs, the other parameters fold away; or click the triangle before the title (▸ collapsed, ▾ expanded); saved in the project</td></tr>
<tr><td>{{key:node.frame|Ctrl+J}}</td><td>Put a frame / note around the selected nodes</td></tr>
<tr><td>{{key:node.group|Ctrl+G}}, {{key:node.ungroup|Ctrl+Alt+G}}</td><td>Group, ungroup</td></tr>
<tr><td>{{key:node.rename|F2}}</td><td>Rename the selected node (a frame too); the name is kept on the node and goes with copies, pastes and saves; empty brings back its own name</td></tr>
<tr><td>{{key:node.tab|Tab}}</td><td>Enter or leave a group</td></tr>
<tr><td>{{key:node.panel|N}}</td><td>Show or hide the parameter panel on the right</td></tr>
<tr><td>{{key:node.fit|Home}}</td><td>Fit all nodes in view</td></tr>
<tr><td>{{key:node.backdrop_out|V}}, {{key:node.backdrop_in|Alt+V}}</td><td>Shrink or enlarge the preview picture behind the node editor (Alt+middle-drag moves it)</td></tr>
</table>
<h3>Toolbar</h3>
<ul>
<li><b>Thumbnails</b>: each node shows its output picture under it.</li>
<li><b>Snap to grid</b>: dragged nodes line up with the grid (hold Ctrl to switch it the other way for the moment).</li>
<li><b>Tidy</b>: align, distribute or automatically arrange the selected nodes.</li>
<li><b>Group ({{key:node.group|Ctrl+G}})</b>: wraps the selected nodes into a group node.</li>
<li><b>Save as preset</b>: saves into the Library's effect presets.</li>
<li><b>Make local</b>: this clip stops sharing the VFX Node and uses a copy of its own.</li>
</ul>
<h3>Groups</h3>
<p>When there are too many nodes, select some and press {{key:node.group|Ctrl+G}} to wrap them into a group node; double-click it (or select it and press {{key:node.tab|Tab}}) to look inside. Inside are two blocks, "Group input" and "Group output"; pull a wire from their empty socket to add an input or output to the group. {{key:node.ungroup|Ctrl+Alt+G}} takes it apart. On the group node a number input has a field of its own (its value is used while nothing is linked into it). Inside a group, {{key:node.panel|N}} opens the <b>group interface</b>: rename, move up or down and delete sockets, and set a number input's minimum, maximum and default (a group node placed later starts at the default; ones already there keep their values).</p>
<p><b>A group is a VFX Node</b> (modeled on Blender's node-group data-block): the node graph inside a group made with {{key:node.group|Ctrl+G}} is a VFX Node of the project (it appears in the VFX list, on the Path tab when it was made in a path effect), and the group node only remembers its ID. <b>Copying a group node</b> ({{key:node.copy|Ctrl+C}}/{{key:node.paste|V|Ctrl+V}}, {{key:node.duplicate|Shift+D}}, copying a clip or an effect) gives <b>another user of the same</b> VFX Node: a change made inside any of them shows in every place that uses it (any clip, any effect), and the number at the right of the group node's title is the user count. Right-click ▸ <b>Make unique (no longer shared)</b> (Blender's Make Single User) makes a copy for that group node only (named with .001) so editing it no longer touches the others; groups nested inside stay shared. The parameters fed from the group's inputs have their own value in each group node; every other setting inside the group is shared. Deleting the last user leaves the VFX Node in the list until you delete it there; deleting it from the list leaves its users with the nodes inside, as plain groups. A VFX Node cannot be put inside itself (not even through another VFX Node). Old projects convert when opened: each old group becomes a VFX Node named after the group (one way: saving writes the new format).</p>
<h3>Exporting a node graph</h3>
<p>File ▸ Export ▸ Node graph…: saves the graph in the node editor as an SVG or a PNG, the selected nodes only if you like, and a PNG at a scale you choose. For documentation, or to show someone when asking a question.</p>"""),

    "guide:blender": ("For Blender users", """<h1>For Blender users</h1>
<p>The node editor is modeled on Blender's compositor: the categories and order of the Add menu, and the nodes' names, sockets, parameters and methods, follow Blender 5.2 as closely as possible (many nodes have been compared one by one with Blender's output). Working with it is similar too: {{key:node.add_menu|Shift+A}}, {{key:node.grab|G}}, {{key:node.delete|X}}, {{key:node.mute|M}}, {{key:node.group|Ctrl+G}}, {{key:node.tab|Tab}}, {{key:node.duplicate|Shift+D}}, Ctrl+right-drag to cut wires. So most of your habits carry straight over.</p>
<h3>The main differences</h3>
<ul>
<li><b>Everything on a wire is a picture</b>: Blender has separate float, vector and color sockets; here they are all pictures, and only the way they are read differs (see "[[types|Data types]]" and "[[rules|Wiring rules]]"). A number is a grayscale picture, so any picture can be used as a number.</li>
<li><b>A node effect is a node group</b>: "Input" and "Parameter input" are the Group Input, and "Output" is the Group Output. Pulling a wire from the empty socket of "Parameter input" is like pulling a new interface out of Blender's Group Input, and that field becomes a parameter in the Effects panel.</li>
<li><b>Angles</b>: angle fields on a node are in degrees, but an angle connected from another node is read as radians, as in Blender.</li>
<li><b>Linear light</b>: Blender's compositor works in linear color, so nodes such as Blur and Glare have a "Linear light" option.</li>
<li><b>Not every Blender node is here</b>: only those useful in a compositor were made; there is no Tracking and there are no Group data-blocks (each effect has its own groups).</li>
<li><b>There are video editing extras</b>: source nodes (picture, video, compound, timeline track, text), Scene Time, vector shape nodes, and KiaseCut's own effects.</li>
<li><b>Your own Blender node groups</b>: the converters under tools/converters turn a compositor node group into a .glsl filter; put it in the Library and use it as a node.</li>
</ul>"""),
}
