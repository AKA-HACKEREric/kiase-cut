# The effect file format (.glsl)

An effect is a text file with the extension `.glsl`. Put it in the `filters` folder of the Library (or a folder inside it) and it appears in the list of effects,
and under "My effects" in the node editor. The built-in effects use the same format, so you can read them as examples (`kiasecut/filters/` in the program's folder).

Contents:

1. Quick start
2. The structure of a file
3. All the headers
4. Parameters
5. What you can use in the shader
6. Several passes
7. Use as a node
8. What an effect acts on, and exporting
9. Making effects with Blender's compositor
10. Particles

---

## 1. Quick start

Effects menu ▸ New custom effect file: type a name, and a file is made in the Library's `filters` folder from the template (`_template.glsl`) and opened in your text editor.
Change it and save. **The program reads it again by itself after saving**, and the places in the project that use it update on the next frame, with no restart.

A minimal effect:

```glsl
// @filter Darken
// @param amount float 0.5 0 1 "Strength"

vec4 effect(vec2 uv) {
    vec4 c = src(uv);
    return vec4(c.rgb * (1.0 - amount), c.a);
}
```

- Lines starting with `// @filter` and the like are **headers**, which declare the name, parameters and so on (see section 3).
- `effect(uv)` is called once for every pixel of the picture and returns that pixel's color. `uv` is a coordinate from 0 to 1, with (0,0) at the top left and (1,1) at the bottom right.
- `src(uv)` reads the input picture. `amount` is a parameter declared by `@param`; the Effects panel grows a number field from 0 to 1 for it.

**Where to put the file**: anywhere under `Library/filters/`. A project remembers the file's path (one inside the Library is saved as `@library/…`, so it is found on another computer or after the Library moves).

**Checking**: Effects menu ▸ Check all effects compiles the built-in effects and those in the Library and lists the ones with problems. An effect with an error does no harm to the program; the panel just shows the error message.

## 2. The structure of a file

An effect = **header comments** + one **`effect()` function** (plus any helper functions of your own).

- You do **not** write `#version`, the `uniform` declarations or `main()`; the program adds them.
- The language is GLSL 3.30 (`#version 330`). `#line` is already set, so the line numbers of compile errors are the lines of your file (the header lines count too).
- `effect(vec2 uv)` must return a `vec4` with **premultiplied alpha** (RGB already multiplied by A). A color grading effect should `unpremultiply` first and `premultiply` after (see section 5).
- Each header line is written `// @name content`, and may be anywhere in the file (by custom at the top).

**Colors outside 0～1:** colors in a node graph may be below 0 or above 1, so an effect should not cut them off with `clamp(color, 0.0, 1.0)`. For limits that are only needed "on the way to 8 bits" (effects on a clip), use `limit8()`: `limit8(x)` holds to 0～1 and `limit8(x, a)` to 0～a (a color no greater than its alpha, say); when the output goes to a node graph's float picture it returns the value unchanged. Ranges the algorithm itself needs (proportions, probabilities, table lookups) use `clamp` as usual. When copying a Blender node, clamp only where Blender does.

## 3. All the headers

Here are all the headers, grouped by use. The details are in the later sections.

### Basics

| Header | Meaning |
|---|---|
| `// @filter name` | The name shown for the effect in lists (the file name if left out) |
| `// @category category` | The category in lists (optional) |
| `// @description text` | A one-line description (optional) |

### Parameters (section 4)

| Header | Meaning |
|---|---|
| `// @param name type default [min max] ["label"]` | Declares a parameter; `menu` is written differently, see section 4 |
| `// @panel name [closed]` | The parameters after it go into a folding panel; `closed` starts it folded; `// @panel -` returns to the top level |
| `// @enable parameter condition` | When the condition does not hold, this parameter is grayed out (not used) |
| `// @step step names…` | How big each step is in these number fields (used by dragging and the up and down keys) |
| `// @px [1080] names…` | These number parameters are lengths in px: scaled along when a compound's resolution is changed with "Scale effects too" on |

### Picture inputs and outputs (section 7)

| Header | Meaning |
|---|---|
| `// @source label [parameter]` | What the socket of the main picture (`src()`) is called on the node; a number parameter may follow, to put its field on this row |
| `// @input name ["label"] [parameter]` | One more picture to read (the node gets another input socket), read in the shader with `input_name(uv)`; may be written several times |
| `// @output name ["label"]` | One more output (the node gets another output socket); `output_index` says which one is being drawn; may be written several times |
| `// @socket in\|out socket kind ["label"]` | The socket carries a kind of value rather than a picture (`float`, `int`, `bool`, `vector`, `color`, `menu`, `curve`), like Blender's sockets |

### Several passes (section 6)

| Header | Meaning |
|---|---|
| `// @passes N` | How many times to draw (default 1, at most 256) |
| `// @precision float` | The earlier passes are stored as 16-bit floats |
| `// @levels numbers… [menu parameter]` | How much each pass's picture is shrunk (for pyramids that shrink and then enlarge) |
| `// @extras numbers or -…` | Which earlier pass's result each pass can read with `extra(uv)` |
| `// @skip passes parameter condition` | These passes are not drawn when the condition holds |
| `// @jumps first-last parameters… : condition` | These passes are jump flooding; the ones that jump further than needed are not drawn |
| `// @shrink expression` | How many more times the `@levels` passes are halved, worked out from the parameters (a big blur is worked out on a small picture) |
| `// @slot name passes…` | These passes draw on the same picture (saves memory) |
| `// @mipmap passes…` | Smaller copies are also made of these passes' pictures, readable with `textureLod` |

### Advanced node behavior (section 7)

| Header | Meaning |
|---|---|
| `// @show parameter-or-input condition` | The node only shows this row when the condition holds |
| `// @label socket condition "label"` | While the condition holds, the socket is called this |
| `// @use input-or-src condition` | When the condition does not hold, this picture is not computed |
| `// @shared` | With several outputs, the passes before the last are drawn once and shared |
| `// @alone output names…` | These outputs only use the last pass and do not look at earlier results |
| `// @bake parameters…` | Writes these menu, integer and tick box parameters into the shader as constants |
| `// @pixelwise` | Each pixel of the result is made from the same pixel of the picture alone, and a transparent pixel stays transparent (only for a filter with one pass). On a layer with one small thing on it, only that part is worked out |
| `// @dynamic name` | The sockets and menu options are decided by the node's own data (a generator in `dynamic.py`) |
| `// @nodes` | This effect is for the node editor: the effect library and a clip's "Add effect" do not list it, while the node editor does. Ones already on clips keep working |
| `// @library [category]` | Only in `nodes/`: this node is just as useful on its own, so the effect library and a clip's "Add effect" list it too (the node editor still does). Without a category its own `@category` is used; a node's category decides its colour, so write another here to file it elsewhere in the library |
| `// @time condition` | `time`, `progress` and `frame` are only read when the condition holds (such as `animated` or `rate != 0`, written as for `@enable`; with several lines, any one of them holding is enough). For a stretch that does not read time, the RAM preview works out one frame and the whole stretch turns green; with no such line while the code uses time, every frame is taken to differ |

## 4. Parameters

Each parameter declared by `@param` grows a field in the Effects panel, and in the shader it is a **`uniform` of the same name**: just read it by name.

### Types

| Type | How to write the default | Type in the shader | Field in the panel |
|---|---|---|---|
| `float` | `0.5` | `float` | Number field, can be keyframed |
| `int` | `4` | `int` | Integer field |
| `bool` | `true` / `false` | `bool` | Tick box |
| `color` | `#rrggbb` or `#rrggbbaa` | `vec4` (RGBA, 0~1, **not** premultiplied) | Color picker |
| `vec2` | `0.5,0.5` | `vec2` | Two number fields (X, Y) |
| `vec3` | `0.1,0.2,0.3` | `vec3` | Three number fields (X, Y, Z) |
| `menu` | An option's name, or its number (from 0) | `int` (which one is picked, from 0) | Drop-down menu |
| `curve` | `0,0,1,1` (a straight line; or the x1,y1,x2,y2 of a cubic-bezier, with x from 0 to 1) | `float[128]` | Curve editor |
| `gradient` | `0:#000000,1:#ffffff` (`position:color`) | `float name_p[32]`, `vec4 name_c[32]`, `int name_n` | Gradient editor |
| `lut` | `""` (a file path) | `vec3 name_apply(vec3 color)`: the color (0~1, not premultiplied) through the .cube; as it is when no file is chosen | A button that picks a .cube file (one per effect) |

### Writing them

- `float`, `int`, `vec2` and `vec3` may be followed by `min max`, which limit the field in the panel (-1000 ~ 1000 if left out).
- At the end you may put a **label** in double quotes, such as `"Radius"`.
- A `menu`'s options come after the default, separated by `|` with the whole list in double quotes, for example
  `// @param mode menu Smooth "Linear|Smooth|Sharp" "Mode"`; in the shader `mode` is 0, 1 or 2.
- Names may only use English letters, digits and underscores, may not start with a digit, may not repeat, and may not clash with the built-in names of section 5.
- Keyframes of tick boxes and menus do not change gradually; the value stays until the next keyframe. Curves and gradients themselves cannot be keyframed.
- When a built-in effect has a `seed` parameter, adding the effect makes a first seed from the current seconds (fractions included), so new effects do not all start from the same pattern.
  The seed can still be changed in the panel, and stays fixed once saved in the project.

### `curve` and `gradient`

- **`curve`**: the curve editor works like the keyframe curve editor (drag points and handles, click empty space to add, Delete to remove; a point can be dragged past others, which stay).
  In the shader, `curve_ease(name, x)` gives the curve's value at x (0~1).
- **`gradient`**: positions 0~1 and 2~32 color stops; colors can have alpha. The editor is that of gradient objects (click below a stop to add, drag to move, double-click to change color and alpha).
  In the shader, `gradient_eval(name_p, name_c, name_n, x, interpolation, color_mode, hue)` gives the gradient's color at x (0~1) (ordinary, not premultiplied RGBA):
  - Interpolation: 0 ease, 1 cardinal, 2 linear, 3 B-spline, 4 constant
  - Color mode: 0 RGB, 1 HSV, 2 HSL (HSV and HSL are always linear)
  - Hue: 0 near, 1 far, 2 clockwise, 3 counterclockwise

  The method follows Blender's Color Ramp.

### Letting colors and numbers read a picture

- A `color` parameter can take a picture, video or compound as its source in the Effects panel (placed on the clip like a mask):
  the effect then reads, at each pixel, the color of the source at that place; where the source does not reach or is transparent, it reads the color you set.
- A `float` parameter has a "Use mask" button in the Effects panel: pick a picture, video or compound (placed on the clip the same way),
  and the effect reads **the number × the brightness at that place** (white is the number itself, black is 0); where the source does not reach or is transparent, it reads the number itself.
- Nothing changes in how you write an effect; just read them by name as usual. But in the shader they are `#define`s, so do not use a parameter's name for another variable,
  and since each pixel may differ, do not use a `float` where something fixed is needed, such as `#if` or an array size.

### Panels, unused parameters, steps

```glsl
// @param type menu Bloom "Bloom|Streaks|Fog Glow" "Type"
// @panel Highlights
// @param threshold float 0.7 0 1 "Threshold"
// @param clamp_on bool false "Clamp brightness"
// @param maximum float 1 0 1 "Maximum"
// @panel Glare
// @param size float 0.5 0 1 "Size"
// @param streaks int 4 1 16 "Streaks"
// @enable maximum clamp_on
// @enable size type == Bloom|Fog Glow
// @enable streaks type != Bloom
```

- **`@panel`**: parameters in no `@panel` are listed first, and the panels follow in the order written; panels can be folded in the Effects panel.
- The conditions of **`@enable parameter condition`**:
  - `boolean_parameter` (used when ticked)
  - `!boolean_parameter`
  - `parameter == value1|value2`
  - `parameter != value`

  A menu's value is written as the option's name (or its number), a number parameter's as a number. One parameter may have several `@enable` lines, and all must hold for it to be used.
  An unused parameter is only grayed out: its value still reaches the shader, and it can still be keyframed.
  **The same way of writing conditions** is used by `@show`, `@use` and `@skip`.
- **`@step step names…`**: how big each step is in the fields of these number parameters (`float`, `vec2`, `vec3`), for dragging and the up and down keys.
  Left out, it follows the size of the range: 0.01 for ranges up to 10, 0.1 up to 100, otherwise 1. Use it to make steps smaller for numbers with a very large range (±1000000, say), or they cannot be dragged well.
- **`@px [1080] names…`**: these number parameters (`float`, `int`, `vec2`, `vec3`) are lengths in px. When a compound's Resolution… is changed with "Scale effects too" on, they (fixed values and keyframes) are multiplied by the same factor as the content, so it looks the same.
  For canvas px (turned into uv with `/ resolution` in the shader) write `@px names…`; for px of a 1080-high canvas (multiplied by `resolution.y / 1080.0` first) write `@px 1080 names…`. Expressions are not changed.

## 5. What you can use in the shader

### Functions

| Name | Meaning |
|---|---|
| `src(vec2 uv)` → `vec4` | Reads the input picture. `uv` (0,0) is the top left and (1,1) the bottom right. Outside the range it takes the color at the edge. **Premultiplied alpha** |
| `original(vec2 uv)` → `vec4` | Reads the picture **before the effect has worked on it** (the same in every pass); used with `@passes`, for example to lay blurred light back over the original in the last pass. Premultiplied alpha |
| `extra(vec2 uv)` → `vec4` | Reads the result of one earlier pass; used with `@extras` (see section 6) |
| `input_name(vec2 uv)` → `vec4` | Reads a picture declared with `@input` (premultiplied alpha); fully transparent when nothing is connected |
| `has_src()`, `has_input_name()` → `bool` | Whether that picture is connected |
| `unpremultiply(vec4)` / `premultiply(vec4)` | Convert between premultiplied and ordinary RGBA |
| `obj_uv(vec2 uv)` / `frame_uv(vec2 p)` → `vec2` | When the effect is on a clip, the clip's **own frame**: `obj_uv` turns `uv` into a place in the clip's box (0~1, (0,0) top left, as the preview's handles have it), `frame_uv` turns it back. Work out centres and sizes that belong to the picture with them, so the effect follows the clip when it is moved, scaled or turned. Off a clip (an effect clip, a node preview) they give back what they are given |
| `obj_turn(vec2 v)` → `vec2` | A direction `v` (canvas px, y down) on the clip's frame as it lies in `uv`: turned and flipped with the clip, the same length; off a clip it is given back as it is |
| `obj_px()` → `vec2`, `obj_center()` → `vec2` | The clip box's size (canvas px, before the clip's scale) and where the clip's middle is in `uv`; off a clip, `resolution` and (0.5, 0.5) |
| `rand(vec2 p)` → `float` | A pseudo-random number from 0 to 1; the same `p` always gives the same result |
| `curve_ease(float c[128], float x)` → `float` | A `curve` parameter's value at x (0~1) |
| `gradient_eval(…)` → `vec4` | A `gradient` parameter's color at x (0~1) (see section 4) |

### Variables

| Name | Type | Meaning |
|---|---|---|
| `resolution` | `vec2` | The size of the **canvas** (pixels), the same whether the preview is a small window, fullscreen or an export |
| `time` | `float` | Seconds since this effect started acting |
| `progress` | `float` | 0~1: how far through the effect's duration |
| `frame` | `int` | The frame number since the effect started acting |
| `pass_index` | `int` | Which pass this is (from 0); used with `@passes` |
| `output_index` | `int` | Which `@output` is being drawn (from 0) |
| `pass_px`, `src_px`, `extra_px` | `vec2` | The pixel size of the picture of this pass, of the previous one and of the one `extra()` reads |
| `scale` | `float` | Always 1 (old effects used it to turn pixels into screen sizes; it is no longer needed and is kept so old files keep working) |

**Parameters measured in pixels**: when the preview is drawn smaller than the canvas, the program converts by the ratio of preview to canvas. So for parameters measured in pixels (radius, distance and so on),
just write canvas pixels and turn them into uv with `offset / resolution`; a small preview, fullscreen and the export all look the same.

**Reserved names**: the names above, plus `source`, `extra_`, `original_`, `uv_`, `fragColor`, `main` and `effect`, cannot be used as names of parameters or `@input`s.

## 6. Several passes

Some effects cannot be drawn in one go: a separable blur goes across first and then down, and bloom shrinks and then enlarges. `@passes` makes `effect()` draw the whole picture several times.

| Header | Meaning |
|---|---|
| `// @passes N` | How many times to draw (default 1, at most 256). From the 2nd pass on, `src()` reads the result of the previous one; read the original picture with `original()` |
| `// @precision float` | Every pass before the last is stored as 16-bit floats (left out or `8bit` means 8 bits), so shadows are not banded and brightness can go above 1 |
| `// @levels numbers… [menu parameter]` | The picture of pass i is the canvas shrunk 2^number times (rounded, never larger than the preview's picture; the `f` in `2f` means the menu does not shrink this pass further). A menu parameter's name may come last: picking the nth option shrinks 2^n times more (like Glare's quality). Passes not listed keep their size. These shrunken pictures are stored as 32-bit floats, for pyramids that shrink and then enlarge (bloom) |
| `// @extras numbers or -…` | Besides `src()` (the previous pass), each pass can read one earlier pass's result with `extra(uv)` (`-` means none). `pass_px`, `src_px` and `extra_px` are the pixel sizes of this pass's, the previous one's and the extra one's pictures |
| `// @skip passes parameter condition` | These passes (`1-23`, a single `3`, or `30-125/6`: every 6th from 30 to 125) are not drawn when the condition holds. The condition is written as for `@enable` (`type != Bloom`, `mode == A\|B`). For passes some settings do not use at all (only bloom uses Glare's chain of shrinking and enlarging). A skipped pass leaves an empty picture for `extra()` to read |
| `// @jumps first-last parameters… : condition` | While the condition holds (written as for `@enable`), passes first to last are a jump flooding chain: the last one jumps 1 pixel, each one before it twice as far (`1-14`: pass 1 jumps 8192). A pass whose jump is not shorter than the picture's long side (everything it reads is outside), or than 4 times "the absolute values of these number parameters added up (canvas px) + 2", is not drawn. The pixels are those of the pass's own picture (use `pass_px`, not `resolution`), turned into canvas px at the end. When a parameter is read from a picture only the long side counts. Example: Dilate/Erode, for its threshold type: `// @jumps 1-14 size falloff_size : kind == Threshold` (the name of the menu's choice as the filter's file writes it) |
| `// @shrink expression` | An expression of the parameters (written as expressions are: `? :`, `&&`, `floor`, `log2`, `min`…; a menu parameter is the number of its choice, a tick is 1 / 0) that gives how many **more** times the `@levels` passes are halved (the ones written `0f` in `@levels` are not). For effects that read far: shrink the picture first, work on the small one, and let the last pass read it back at full size (Blur: from 64 px up it works on a small picture; a 300 px blur at 1080p went from 58 ms to 2 ms). The shader reads the number as `shrink_` (int), and `@skip` can ask about it (`// @skip 0-2 shrink_ == 0`). It counts as 0 when a parameter the expression uses is read from a picture, when the preview is that small already, or when only a few pixels would be left. With `@shrink` the menu parameter at the end of `@levels` cannot be used |
| `// @slot name passes…` | These passes of `@levels` (written as for `@skip`: `30-125/6 32`) share one picture instead of having one each. For many passes that take turns on two or three pictures (Glare's streaks: each iteration of each streak); make sure a pass read with `extra()` is not overwritten by another of the same name before it is read |
| `// @mipmap passes…` | After these passes of `@levels` are drawn, a chain of smaller and smaller copies is made (each half the size, like mipmaps). A later pass reading it can use `textureLod(source, uv, level)` or `textureLod(extra_, uv, level)` to read a level directly (0 is full size, 1 half and so on; fractions are allowed), getting the average of a large block in one read. For reading far and wide (Glare's fog glow). The pictures of these passes are drawn at the nearest power of 2 (1920×1080 → 2048×1024, say), so that each copy is exactly half; read the size with `src_px` and do not assume that one of its pixels is one pixel of the frame. It cannot be combined with `@slot` on the same pass |

An example with two passes: a blur that goes across in the first and down in the second.

```glsl
// @filter Simple blur
// @passes 2
// @param radius float 4 0 50 "Radius (px)"

vec4 effect(vec2 uv) {
    vec2 dir = pass_index == 0 ? vec2(1.0, 0.0) : vec2(0.0, 1.0);
    vec4 sum = vec4(0.0);
    for (int i = -8; i <= 8; i++)
        sum += src(uv + dir * float(i) / 8.0 * radius / resolution);
    return sum / 17.0;
}
```

## 7. Use as a node

Every effect (built-in or in the Library) is a node in the node editor, using the same file; nothing extra to write:

- `src()` is the first input socket, and pictures declared with `@input` are the other input sockets.
- `float` and `color` parameters have sockets too: connect a picture and each pixel reads it. In a node a `float` reads the picture's brightness itself,
  not multiplied by the number in the panel and not held to 0~1, so if a value node gives 50, the effect reads 50.
- Each node is drawn once (one shader pass), so effects with `@passes` or `@levels` can be nodes too.
- `kiasecut/filters/nodes/` holds effects written specially for nodes (mix, math, separating and combining channels, set alpha, transform, picture sources),
  written exactly like ordinary effects, so they make good examples.

```glsl
// @filter Mix
// @input b "B"
// @param fac float 1 0 1 "Factor"
vec4 effect(vec2 uv) {
    vec4 a = unpremultiply(src(uv)), b = unpremultiply(input_b(uv));
    ...
}
```

A node graph is itself an effect (Add effect ▸ Node effect), saved on the clip. "Save as preset" puts it in the Library's effect presets, with the graph, settings and picture sources.

### Sockets

| Header | Meaning |
|---|---|
| `// @source label [parameter…]` | What the socket of the main picture (`src()`) is called (the default is "Image"). Follow it with a number, vector or colour parameter's name and that parameter's field goes on this row, hidden once wired. Several may follow: the node shows the first one `@show` lets be seen (as Mix's A is a colour, a number or a vector by its data type), and a value linked in reaches each |
| `// @input name ["label"] [parameter…]` | One more picture (`input_name(uv)`, premultiplied alpha, fully transparent when not connected). Parameters (numbers, vectors, colours; one or several) may follow here too, to put their field on the row. May be written several times |
| `// @output name ["label"]` | One more output; when written, these replace the single "Image" output (the name `-` is the unnamed main output, which old links name). Each connected output is drawn once, and in the shader `output_index` is its order (from 0), which decides the picture to output. Example: `nodes/separate_color.glsl` (Separate Color) |
| `// @socket in\|out socket kind ["label"]` | The socket carries a kind of value rather than a picture: `image`, `float`, `int`, `bool`, `vector`, `color`, `menu` or `curve`. A socket of `-` is the main one (`src` for `in`, the main output for `out`). This only affects the socket's color and shape and how it is wired; the value is still a picture |

### Showing and computing only what is used

| Header | Meaning |
|---|---|
| `// @show parameter-or-input condition` | The node only shows this row (a parameter or `@input` socket, or an `@output`; `out` is the unnamed main output) when the condition holds. Operations that are not used take no room (like Blender's Math). The parameter is grayed out in the panel too |
| `// @label socket menu == choice\|choice "label"` | While the condition holds, this input, output or parameter is called this (`out`: the unnamed main output); several lines may be written, the first that holds is used. As Separate Color's outputs are Hue, Saturation, Value in HSV. Example: `nodes/separate_color.glsl` |
| `// @use input-or-src condition` | When the condition does not hold, this picture is not computed (in the node graph it counts as not connected), as Blender's Switch only computes the side in use. Examples: `nodes/switch.glsl`, `nodes/menu_switch.glsl` |
| `// @bake parameters…` | These menu, integer and tick box parameters are written into the shader as constants (compiled once per setting, and the driver drops the unused branches). Use it to block very expensive code behind an `if` |
| `// @data name` | Reads a data texture computed beforehand on the CPU, a `sampler2D data_name_` in the shader (read it with `texelFetch`). There are `blue_noise` (64×64 cells, each: the point's x and y in the cell, its order 0～1, whether there is a point), `blue_threshold` (a 64×64 blue noise threshold picture, red 0～1) and `wavelet` (128×128, a wavelet noise tile in each of the four channels), see `noisedata.py`. At most one per effect |
| `// @dynamic name` | This effect's sockets and menu options are decided by the node's own data (`node["items"]`) instead of being fixed in the header: the generator of the same name in `kiasecut/dynamic.py` writes the effect's text from the node's options. Example: `nodes/menu_switch.glsl` (Menu Switch, whose options can be added, renamed and deleted). The file itself keeps three default options |

### Several outputs

| Header | Meaning |
|---|---|
| `// @shared` | With `@output` and `@passes`: only the last pass looks at `output_index`, so when several outputs are wanted, the passes before the last are drawn once and shared by all (as a Blender node gives every output in use from one run), and each output only adds its own last pass. Without it, each output is drawn from scratch |
| `// @alone output names…` | With `@shared`: these outputs only use the last pass and do not look at earlier results (Glare's highlights only need the original), so when only these are wanted, the earlier passes are not drawn |

## 8. What an effect acts on, and exporting

- An effect **on a clip** only processes what that clip draws (its transform included).
- An effect **as a clip of its own on the timeline** processes the combined picture of **all the tracks below it**, for as long as the clip lasts.
- Both can have a mask, and outside the mask things stay as they were; the clip's "Opacity" is the strength of the effect.
- Every effect has an effect mix (0~100%, can be keyframed): the effect's result is mixed with the picture it received in that proportion, and 0% is not applying it.
- **Exporting**: projects with effects are exported with the built-in picture renderer (the same as the preview), which needs OpenGL 3.3 (ordinary graphics drivers have it).

## 9. Making effects with Blender's compositor

`tools/converters/compositor_to_hyprshade.py` is a Blender add-on. Build the effect as a **node group** in the compositor,
choose Node ▸ "Export as Shader / Filter" ▸ format "KiaseCut filter (.glsl)", and put the `.glsl` it writes into the Library's `filters` folder.

**Inputs and parameters**

- Where the picture (the clip's) comes from: a Color socket called `Image` or `Input` among the group inputs (otherwise the first Color input),
  the unconnected `Image` / `Input` socket of the group node, or an Image node called "Input". So Blender does not need to keep a picture loaded.
- The group's inputs (other than Image / Input) become parameters, adjustable and keyframable in the panel: Float → `float`, Integer → `int`, Boolean → `bool`,
  Color → `color`, Vector → `vec3` (2D vector → `vec2`), Menu → `menu`. A group input's minimum and maximum are the field's range.
- **Panels** in the group's interface become `// @panel` and fold the same way; panels closed by default are still closed after exporting.
- Each output of the Group Output is written as an `@output` (the one originally selected comes first, so used as an ordinary effect the result is the same).
- Menu inputs become drop-down menus that can still be switched and keyframed after exporting (also through reroutes and into Menu inputs of inner groups):
  connected to a Menu Switch, the options are the Menu Switch's items; connected to a node's own menu (Glare's Type and Quality, Blur's type and so on),
  the options are that menu's, the exported file has one copy of the code for each option, and the parameter picks which one runs.

**Node support**

- The `Scene Time` node uses the clip's time (`time`).
- The sample counts of `Blur`, `Glare`, `Dilate/Erode`, `Pixelate` and so on are in the `#define` section of the file, where you can change them.
- All seven types of `Glare` can be exported (with Quality, Clamp, Saturation, Tint and the Highlights output): Fog Glow, Streaks and Simple Star follow Blender's methods;
  Ghosts is a sampled approximation (a little grainy; a larger `GHOST_SAMPLES` is smoother but slower), and Kernel with a kernel image connected only outputs the highlights.
  The Iterations of Simple Star and Ghosts (and Simple Star's Fade) are fixed when exporting.
- `#define LINEARIZE 1`: works in linear light as Blender does (the default); `FLIP_Y` and `COMPOSITE_OVER_SCREEN` are in the `#define` section too.

**Limits**

- Options that decide the structure (Interpolation, a node's own type menu and so on) are fixed when exporting unless connected to a Menu input of the group.
- A Switch or Index Switch connected to a group input (a parameter) or to a computed value can still be switched after exporting.
- `String to Image` is not supported (use the editor's text clips for text).

## 10. Particles

An effect with a `// @particles` line is a **particle effect**: after the last pass, each particle also draws a quad (instanced drawing, so even tens of thousands at once are easy).
You need not write `effect()` (without it the picture stays as it was and the particles are drawn on top). The built-in `sparks.glsl` is the shortest example; `particle_system.glsl` is a general one: emitters, forces, ground bounce, turbulence, shapes, trails and particles bursting from a picture.

| Header | Meaning |
|---|---|
| `// @particles max [count parameter]` | The most particles there can be (1 to 200000). It may be followed by the name of an `int` parameter, which in the panel is how many there are now (no more than the maximum). With `+name*child_parameter` after that, each particle also carries that many child particles (numbered after all the particles and trails: from `id` subtract `count*(trail+1)`, then `/ children` is the parent and `% children` the child's number; a child can be born at any time in its parent's life, and the parent's position then is worked out with the same formula). Written as `name*(trail_parameter+1)`, each particle is drawn "trail parameter + 1" times (a trail: the same particle drawn at several earlier moments; in `particle(id, …)`, `id / times` is the particle and `id % times` the copy) |

You write two functions:

```glsl
bool particle(int i, out Particle p)       // how particle i looks at this moment; return false to leave it out
vec4 sprite(vec2 q, vec4 color, vec4 data) // the color at point q of the particle's quad (q from -1 to 1); without it, a soft round dot
```

`Particle` has these fields:

| Field | Meaning |
|---|---|
| `pos` | Position, in canvas pixels from the top left |
| `size` | Half the width and height of the quad, in canvas pixels |
| `rot` | How far it is turned (radians, clockwise on screen) |
| `color` | Color (RGBA, **not** premultiplied) |
| `data` | Four numbers to pass to `sprite()` |

- **Particles have no state**: `particle()` can only work out the position from the number `i`, `time` and the parameters; it cannot remember the previous frame. So jumping anywhere on the timeline, playing backwards and exporting all give every frame exactly as if drawn on its own.
  For continuous emission: particle `i` is reborn every `life` seconds (offset by `i / count` of a period), using "which rebirth this is" as part of the random number; motion with drag is computed directly with a formula (see `sparks.glsl`).
- `sprite()` returns a color with **premultiplied alpha**. With alpha lower than the color, the particle **brightens** the picture (like light); alpha 0 is pure addition.
- Parameters are `uniform`s of the same name, readable in both `particle()` and `sprite()`; `resolution`, `time`, `rand()` and `src(uv)` work as well.
- The same code is compiled in both the vertex and fragment stages: the vertex stage calls `particle()` and the fragment stage `sprite()`.
  Do not use `discard` or `dFdx` in `particle()`, and do not use `pos` as a global name. When they must be written apart, the vertex stage has `#define VERTEX_STAGE`.
- Built-in particle effects (`@nodes`) are not under "Add effect": particles are a kind of basic object (`assets.py`'s particles: each parameter is an object setting starting with `pt_`, changed in Properties), and the node editor can still call them up. Lengths (pixels) are based on a canvas 1080 high, so canvases of other sizes look the same.
- A particle effect cannot be merged with other effects into one pass (`fuse.py`).
- `// @sprite color_parameter_name`: the picture, video or compound chosen as the source of that color parameter in the Effects panel is what the particles look like. In `sprite()`,
  read it with `sprite_picture(q)` (q from -1 to 1, returns a color with premultiplied alpha); `sprite_picture_size()` is its size in pixels and `has_sprite_picture()` whether one is chosen.
  With a video every particle shows the current frame. The other ways parameters read pictures (colors and numbers) do nothing in particle effects.
