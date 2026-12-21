import { useState } from 'react'
import type { ToolCall } from '../types'

export function ToolCallTrace({ calls }: { calls: ToolCall[] }) {
  const [open, setOpen] = useState(false)
  if (calls.length === 0) return null
  return (
    <div className="mt-1 text-xs">
      <button onClick={() => setOpen((v) => !v)} className="text-neutral-400 hover:text-neutral-600">
        {open ? '\u25be' : '\u25b8'} {calls.length} tool call{calls.length > 1 ? 's' : ''}
      </button>
      {open && (
        <div className="mt-1 space-y-1 rounded-lg bg-neutral-50 p-2 font-mono">
          {calls.map((c, i) => (
            <div key={i}>
              <div className="text-neutral-700">
                {c.name}({JSON.stringify(c.args)})
              </div>
              {c.result && <div className="whitespace-pre-wrap text-neutral-400">{'-> ' + c.result}</div>}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
