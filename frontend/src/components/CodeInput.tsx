import { useRef, useState } from 'react'

interface Props {
  code: string
  onChange: (value: string) => void
  disabled: boolean
  useDiff: boolean
  onUseDiffChange: (value: boolean) => void
  baseCode: string
  onBaseCodeChange: (value: string) => void
}

const MAX_LENGTH = 20_000

export function CodeInput({
  code,
  onChange,
  disabled,
  useDiff,
  onUseDiffChange,
  baseCode,
  onBaseCodeChange,
}: Props) {
  const fileRef = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)

  const readFile = async (file: File) => {
    const text = await file.text()
    onChange(text.slice(0, MAX_LENGTH))
  }

  const onDrop = async (event: React.DragEvent<HTMLTextAreaElement>) => {
    event.preventDefault()
    setDragging(false)
    const file = event.dataTransfer.files?.[0]
    if (file) await readFile(file)
  }

  return (
    <div className="flex h-full flex-col gap-3">
      <div className="flex items-center justify-between">
        <label className="text-sm font-medium text-slate-300">待审查代码</label>
        <div className="flex items-center gap-3 text-xs text-slate-400">
          <button
            type="button"
            onClick={() => fileRef.current?.click()}
            disabled={disabled}
            className="rounded border border-slate-700 px-2 py-1 hover:border-slate-500 hover:text-slate-200 disabled:opacity-40"
          >
            选择文件
          </button>
          <span className={code.length > MAX_LENGTH ? 'text-red-400' : ''}>
            {code.length} / {MAX_LENGTH}
          </span>
        </div>
      </div>

      <input
        ref={fileRef}
        type="file"
        accept=".py,.txt,.js,.ts"
        className="hidden"
        onChange={async (event) => {
          const file = event.target.files?.[0]
          if (file) await readFile(file)
          event.target.value = ''
        }}
      />

      <textarea
        value={code}
        disabled={disabled}
        spellCheck={false}
        onChange={(event) => onChange(event.target.value)}
        onDragOver={(event) => {
          event.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        placeholder="粘贴代码，或把文件拖进来…"
        className={`min-h-[320px] flex-1 resize-none rounded-lg border bg-slate-900/70 p-4 text-[13px] leading-6 text-slate-200 outline-none transition placeholder:text-slate-600 disabled:opacity-60 ${
          dragging ? 'border-sky-500' : 'border-slate-800 focus:border-slate-600'
        }`}
      />

      <div className="rounded-lg border border-slate-800 bg-slate-900/40 p-3">
        <label className="flex cursor-pointer items-center gap-2 text-sm text-slate-300">
          <input
            type="checkbox"
            checked={useDiff}
            disabled={disabled}
            onChange={(event) => onUseDiffChange(event.target.checked)}
            className="h-4 w-4 accent-sky-500"
          />
          提供改动前版本（启用 diff 模式，质量审查更准确）
        </label>

        {useDiff && (
          <textarea
            value={baseCode}
            disabled={disabled}
            spellCheck={false}
            onChange={(event) => onBaseCodeChange(event.target.value)}
            placeholder="粘贴改动前的代码…"
            className="mt-3 min-h-[120px] w-full resize-none rounded border border-slate-800 bg-slate-950/60 p-3 text-[13px] leading-6 text-slate-300 outline-none focus:border-slate-600 disabled:opacity-60"
          />
        )}
      </div>
    </div>
  )
}
