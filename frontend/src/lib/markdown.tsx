import type { ReactNode } from 'react'

/** Genie's replies use a handful of plain-text markdown conventions (bold,
 * line breaks, "- " bullets) -- render just those, inline, with no library:
 * the output is never untrusted HTML, so nothing here needs sanitizing. */
function renderInlineMarkdown(text: string): ReactNode[] {
  const boldSplit = text.split(/(\*\*[^*]+\*\*)/g)
  return boldSplit.map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return <strong key={i}>{part.slice(2, -2)}</strong>
    }
    return <span key={i}>{part}</span>
  })
}

export function MessageText({ text }: { text: string }) {
  const lines = text.split('\n')
  return (
    <>
      {lines.map((line, i) => {
        const bullet = line.match(/^[-*]\s+(.*)/)
        return (
          <div key={i} className={bullet ? 'pl-3' : undefined}>
            {bullet ? <>&bull; {renderInlineMarkdown(bullet[1])}</> : renderInlineMarkdown(line)}
          </div>
        )
      })}
    </>
  )
}
