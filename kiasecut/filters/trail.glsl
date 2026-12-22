// @filter 軌跡
// @category 時間
// @description 在動的東西拖出一條連續的尾巴，越後面越淡：片段在過去這段時間裡密密地畫很多次。取樣越多尾巴越平滑、也越慢；尾端大小小於 1 尾巴會越來越細
// @param length float 0.3 0 5 "長度（秒）"
// @param samples int 32 2 64 "取樣"
// @param start float 0.8 0 1 "開頭的不透明度"
// @param end_scale float 1 0 3 "尾端大小"
// @param mode menu 在後面 "在後面|在前面|相加|濾色|變亮" "疊加方式"
// @param tint color #ff3cb4 "顏色"
// @param amount float 0 0 1 "染色"
// @param show_clip bool true "顯示原本的"
// 動態效果：畫面本身不變，程式把整個片段（連同它的其他效果）在過去這段時間裡畫很多次再疊起來
vec4 effect(vec2 uv) {
    return src(uv);
}
