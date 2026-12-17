// @filter AI 降噪
// @category 模糊
// @description 用 Blender「降噪」節點用的同一個 AI（Intel Open Image Denoise）把雜訊抹掉，細節和邊緣留得最多，但很慢（1080p 一格大約一秒，在處理器上算）：算過的畫面會記住，停著或回到同一格不會再算。品質：快、平衡、高。關掉「預覽時也算」就只在匯出時降噪，剪輯時不會卡
// @param quality menu 平衡 "快|平衡|高" "品質"
// @param preview bool true "預覽時也算"
// 這個效果由程式在處理器上算（aidenoise.py）；這裡只讓畫面照原樣過去
vec4 effect(vec2 uv) {
    return src(uv);
}
