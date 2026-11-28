// 只在系统浏览器里打开 Gemini 的原对话。窗口间接到的地址也要检查。
export function geminiConversationUrl(value: string): string | null {
  try {
    const url = new URL(value.trim())
    if (url.origin !== 'https://gemini.google.com' || url.username || url.password ||
        !/^\/(?:u\/[0-9]{1,3}\/)?app\/[A-Za-z0-9_-]{6,128}\/?$/.test(url.pathname)) return null
    return `${url.origin}${url.pathname.replace(/\/$/, '')}`
  } catch {
    return null
  }
}
