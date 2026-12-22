// @filter 殘影
// @category 時間
// @description 片段在之前幾格的樣子一個一個留在後面，越早的越淡（像 After Effects 的 Echo）：位置、關鍵幀、文字和形狀的動畫、影片的畫面都會留下殘影。間隔是負的就變成之後的樣子跑在前面
// @param copies int 4 1 32 "數量"
// @param delay float 3 -60 60 "間隔（格）"
// @param start float 0.7 0 1 "第一個的不透明度"
// @param decay float 0.7 0 1 "衰減"
// @param mode menu 在後面 "在後面|在前面|相加|濾色|變亮" "疊加方式"
// @param tint color #00c8ff "顏色"
// @param amount float 0 0 1 "染色"
// @param show_clip bool true "顯示原本的"
// @step 1 delay
// 動態效果：畫面本身不變，程式把整個片段（連同它的其他效果）在之前幾格各畫一次再疊起來
vec4 effect(vec2 uv) {
    return src(uv);
}
