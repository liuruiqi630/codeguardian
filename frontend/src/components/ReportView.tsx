import { MarkdownBlock } from './MarkdownBlock'

export interface Section {
  title: string
  body: string
}

export function splitSections(markdown: string): Section[] {
  const sections: Section[] = []
  let title = ''
  let body: string[] = []

  for (const line of markdown.split('\n')) {
    if (line.startsWith('## ')) {
      if (title || body.join('\n').trim()) {
        sections.push({ title, body: body.join('\n') })
      }
      title = line.slice(3).trim()
      body = []
    } else {
      body.push(line)
    }
  }
  sections.push({ title, body: body.join('\n') })

  return sections.filter((section) => section.title || section.body.trim())
}

// 第一节（确定性事实）最值得先看，默认展开；其余也展开但可折叠
export function ReportView({ report }: { report: string }) {
  const sections = splitSections(report)

  return (
    <div className="space-y-3">
      {sections.map((section, index) => (
        <details
          key={`${section.title}-${index}`}
          open
          className="group rounded-lg border border-slate-800 bg-slate-900/50"
        >
          {section.title && (
            <summary className="flex cursor-pointer list-none items-center justify-between px-4 py-3 text-sm font-medium text-slate-200">
              <span>{section.title}</span>
              <span className="text-xs text-slate-500 transition group-open:rotate-180">▾</span>
            </summary>
          )}
          <div className="border-t border-slate-800 px-4 py-3">
            <MarkdownBlock content={section.body} />
          </div>
        </details>
      ))}
    </div>
  )
}
