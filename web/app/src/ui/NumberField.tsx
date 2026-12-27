import { useEffect, useRef, useState } from 'react';

interface NumberFieldProps {
  label: string;
  value: number | null;
  placeholder: string;
  onChange: (value: number | null) => void;
  /** How the value is written, and what a text means: null if it means nothing. Plain numbers without them. */
  show?: (value: number) => string;
  read?: (text: string) => number | null;
}

/** A number, or a moment, that may be empty. It takes effect on Enter or when the field is left, not while typing. */
export function NumberField(props: NumberFieldProps) {
  const { label, value, placeholder, onChange, show = String, read = readNumber } = props;
  const shown = value === null ? '' : show(value);
  const [text, setText] = useState(shown);
  const [wrong, setWrong] = useState(false);
  const typing = useRef(false);
  useEffect(() => {
    if (typing.current) return;
    setText(shown);
    setWrong(false);
  }, [shown]);

  const apply = () => {
    if (!typing.current) return;
    const next = text.trim() === '' ? null : read(text);
    if (next === null && text.trim() !== '') return setWrong(true);
    typing.current = false;
    setWrong(false);
    onChange(next);
    // In case the value stays the same, although the text does not.
    setText(next === null ? '' : show(next));
  };
  return (
    <input
      type="text"
      inputMode={read === readNumber ? 'decimal' : undefined}
      className="number-field"
      aria-label={label}
      aria-invalid={wrong}
      title={wrong ? 'This cannot be read' : undefined}
      placeholder={placeholder}
      value={text}
      onChange={(event) => {
        typing.current = true;
        setText(event.target.value);
        setWrong(false);
      }}
      onBlur={apply}
      onKeyDown={(event) => {
        if (event.key === 'Enter') apply();
        if (event.key === 'Escape') {
          typing.current = false;
          setText(shown);
          setWrong(false);
        }
      }}
    />
  );
}

function readNumber(text: string): number | null {
  const number = Number(text.replace(/[\s,]/g, ''));
  return Number.isFinite(number) ? number : null;
}
