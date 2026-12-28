import { createHighlighterCore, type HighlighterCore } from 'shiki/core'
import { createOnigurumaEngine } from 'shiki/engine/oniguruma'
import python from 'shiki/langs/python.mjs'
import json from 'shiki/langs/json.mjs'
import bash from 'shiki/langs/bash.mjs'
import markdown from 'shiki/langs/markdown.mjs'
import diff from 'shiki/langs/diff.mjs'
import githubDark from 'shiki/themes/github-dark.mjs'

let promise: Promise<HighlighterCore> | null = null

function getHighlighter(): Promise<HighlighterCore> {
  if (!promise) {
    promise = createHighlighterCore({
      themes: [githubDark],
      langs: [python, json, bash, markdown, diff],
      engine: createOnigurumaEngine(import('shiki/wasm')),
    })
  }
  return promise
}

/** 返回 shiki 生成的 HTML（内部已转义，可安全注入）。 */
export async function highlight(code: string, lang: string): Promise<string> {
  const hl = await getHighlighter()
  const loaded = hl.getLoadedLanguages()
  const use = loaded.includes(lang) ? lang : 'text'
  return hl.codeToHtml(code, { lang: use, theme: 'github-dark' })
}
