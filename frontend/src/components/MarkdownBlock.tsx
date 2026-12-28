import { useEffect, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { highlight } from '../lib/highlight'

function CodeBlock({ code, lang }: { code: string; lang: string }) {
  const [html, setHtml] = useState('')

  useEffect(() => {
    let alive = true
    highlight(code, lang)
      .then((result) => {
        if (alive) setHtml(result)
      })
      .catch(() => {
        if (alive) setHtml('')
      })
    return () => {
      alive = false
    }
  }, [code, lang])

  if (!html) {
    return (
      <pre className="my-3 overflow-x-auto rounded-lg border border-slate-800 bg-slate-950 p-4 text-[12.5px] leading-6 text-slate-200">
        <code>{code}</code>
      </pre>
    )
  }

  // shiki 输出的 HTML 已对代码文本做转义，可安全注入
  return <div className="shiki-block my-3" dangerouslySetInnerHTML={{ __html: html }} />
}

export function MarkdownBlock({ content }: { content: string }) {
  return (
    <div className="md-body">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          pre: (props: any) => <>{props.children}</>,
          code: (props: any) => {
            const text = String(props.children ?? '')
            const match = /language-(\w+)/.exec(props.className ?? '')
            if (!match) {
              return (
                <code className="rounded bg-slate-800 px-1 py-0.5 text-[12px] text-emerald-300">
                  {props.children}
                </code>
              )
            }
            return <CodeBlock code={text.replace(/\n$/, '')} lang={match[1]} />
          },
          a: (props: any) => (
            <a
              {...props}
              target="_blank"
              rel="noreferrer noopener"
              className="text-sky-400 underline decoration-sky-500/40"
            />
          ),
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  )
}
