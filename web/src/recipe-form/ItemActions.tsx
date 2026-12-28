/** An item's buttons: move it up or down, or remove it. */
export function ItemActions({
  idBase,
  label,
  index,
  count,
  onMove,
  onRemove,
}: {
  idBase: string;
  label: string;
  index: number;
  count: number;
  onMove: (delta: number) => void;
  onRemove: () => void;
}) {
  return (
    <div className="item-actions">
      <button
        type="button"
        id={`${idBase}-up`}
        className="button icon-button"
        aria-label={`Move ${label} up`}
        disabled={index === 0}
        onClick={() => onMove(-1)}
      >
        ↑
      </button>
      <button
        type="button"
        id={`${idBase}-down`}
        className="button icon-button"
        aria-label={`Move ${label} down`}
        disabled={index === count - 1}
        onClick={() => onMove(1)}
      >
        ↓
      </button>
      <button
        type="button"
        className="button icon-button remove"
        aria-label={`Remove ${label}`}
        onClick={onRemove}
      >
        ✕
      </button>
    </div>
  );
}
