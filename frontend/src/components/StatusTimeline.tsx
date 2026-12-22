// Real stage order the simulator advances through (backend/app/simulator/engine.py
// STAGE_FLOW) -- never invented, so this always matches what track_order can return.
const STAGES = ['PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED']

const LABELS: Record<string, string> = {
  PLACED: 'Placed',
  ACCEPTED: 'Accepted',
  PREPARING: 'Preparing',
  OUT_FOR_DELIVERY: 'On the way',
  DELIVERED: 'Delivered',
}

export function StatusTimeline({ status }: { status: string }) {
  if (status === 'CANCELLED') {
    return <p className="text-sm font-medium text-red-600">Cancelled</p>
  }
  const current = STAGES.indexOf(status)
  return (
    <div className="flex items-center">
      {STAGES.map((stage, i) => (
        <div key={stage} className="flex flex-1 items-center last:flex-none">
          <div className="flex flex-col items-center gap-1">
            <div
              className={
                'h-2.5 w-2.5 rounded-full ' +
                (i <= current ? 'bg-orange-600' : 'bg-neutral-200')
              }
            />
            <span
              className={
                'whitespace-nowrap text-[10px] ' + (i <= current ? 'text-neutral-700' : 'text-neutral-300')
              }
            >
              {LABELS[stage]}
            </span>
          </div>
          {i < STAGES.length - 1 && (
            <div className={'mx-1 h-0.5 flex-1 ' + (i < current ? 'bg-orange-600' : 'bg-neutral-200')} />
          )}
        </div>
      ))}
    </div>
  )
}
