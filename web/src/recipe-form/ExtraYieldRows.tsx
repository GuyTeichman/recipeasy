import { type ExtraYieldDraft, MAX_EXTRA_YIELDS } from './draft';
import { type FieldTools, inputId } from './formTools';

/**
 * The recipe's extra yields (#257), each a row under the main yield: the same batch in other terms
 * ("18 cupcakes", in a muffin tin). Read-only on a variant, which has its base's.
 */
export function ExtraYieldRows({
  extraYields,
  readOnly,
  tools: { field, errorFor, itemErrors },
  onChange,
  onAdd,
  onRemove,
}: {
  extraYields: ExtraYieldDraft[];
  readOnly: boolean;
  tools: FieldTools;
  onChange: (key: string, patch: Partial<ExtraYieldDraft>, field: string) => void;
  onAdd: () => void;
  onRemove: (key: string) => void;
}) {
  if (readOnly && extraYields.length === 0) return null;
  return (
    <div className="extra-yields">
      {extraYields.length > 0 && (
        <ol className="edit-list" aria-label="Other yields">
          {extraYields.map((extra, index) => {
            const path = `extra_yields.${extra.key}`;
            const input = (
              name: 'quantity' | 'unit' | 'note' | 'tin',
              label: string,
              props = {},
            ) => (
              <div className="field">
                <label htmlFor={inputId(`${path}.${name}`)}>{label}</label>
                <input
                  type="text"
                  {...field(`${path}.${name}`)}
                  {...props}
                  readOnly={readOnly || undefined}
                  value={extra[name]}
                  onChange={(event) => onChange(extra.key, { [name]: event.target.value }, name)}
                />
                {errorFor(`${path}.${name}`)}
              </div>
            );
            return (
              <li key={extra.key} className="edit-item">
                <div className="field-row" role="group" aria-label={`Other yield ${index + 1}`}>
                  {input('quantity', 'Or makes', { inputMode: 'decimal', className: 'narrow' })}
                  {input('unit', 'Unit', { placeholder: 'cups, cupcakes' })}
                  {input('note', 'Note (optional)', { placeholder: 'to frost' })}
                  {input('tin', 'Tin (optional)', { placeholder: 'muffin tin' })}
                  {!readOnly && (
                    <button
                      type="button"
                      className="icon-button"
                      aria-label={`Remove other yield ${index + 1}`}
                      onClick={() => onRemove(extra.key)}
                    >
                      ✕
                    </button>
                  )}
                </div>
                {itemErrors('extra_yields', extra.key)}
              </li>
            );
          })}
        </ol>
      )}
      {!readOnly && extraYields.length < MAX_EXTRA_YIELDS && (
        <button type="button" id="add-extra-yield" className="add" onClick={onAdd}>
          + another yield
        </button>
      )}
    </div>
  );
}
