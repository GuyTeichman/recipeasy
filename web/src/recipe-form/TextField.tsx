import type { InputHTMLAttributes } from 'react';
import { RECIPE_FIELDS, type RecipePath } from './fields';
import { type FormTools, inputId } from './formTools';

/** One of the recipe's own fields (`RECIPE_FIELDS`) as a labelled text input. */
export function TextField({
  form,
  path,
  label,
  ...props
}: {
  form: FormTools;
  path: RecipePath;
  label: string;
} & Omit<InputHTMLAttributes<HTMLInputElement>, 'form'>) {
  const { draft, update, field, errorFor } = form;
  return (
    <div className="field">
      <label htmlFor={inputId(path)}>{label}</label>
      <input
        type="text"
        {...field(path)}
        {...props}
        value={draft[RECIPE_FIELDS[path].prop]}
        onChange={(event) =>
          update({ ...draft, [RECIPE_FIELDS[path].prop]: event.target.value }, path)
        }
      />
      {errorFor(path)}
    </div>
  );
}
