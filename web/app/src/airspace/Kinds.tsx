import { useEffect, useRef, useState } from 'react';
import type { AirspaceGroup, AirspaceKind } from '@visualizair/sdk';
import { count } from '../format';
import { useStateKey, useViewer } from '../hooks';
import { IconButton } from '../ui/controls';
import { Swatch } from './Swatch';
import { setAero, useAero } from './useAero';
import { className, GROUPS, kindName } from './words';

interface KindsProps {
  groups: Map<AirspaceGroup, AirspaceKind[]>;
  /** Areas of class F or G are among the controlled kinds. */
  hasUncontrolled: boolean;
  chosen: readonly AirspaceKind[];
}

/** The groups with their colours, to tick as a whole or kind by kind. */
export function Kinds({ groups, hasUncontrolled, chosen }: KindsProps) {
  const viewer = useViewer();
  const { kinds: counts } = useAero().counts();
  const set = (kinds: AirspaceKind[], on: boolean) => {
    const rest = chosen.filter((kind) => !kinds.includes(kind));
    setAero(viewer, { kinds: on ? [...rest, ...kinds] : rest, airspaces: true });
  };
  return (
    <ul className="kinds">
      {GROUPS.filter(({ group }) => groups.has(group)).map(({ group, name }) => (
        <Group
          key={group}
          colours={group === 'controlled' && hasUncontrolled ? [group, 'uncontrolled'] : [group]}
          name={group === 'controlled' && hasUncontrolled ? 'Controlled, and class F or G' : name}
          kinds={groups.get(group)!}
          {...{ counts, chosen }}
          onSet={set}
        />
      ))}
    </ul>
  );
}

interface GroupProps {
  colours: AirspaceGroup[];
  name: string;
  kinds: AirspaceKind[];
  counts: Map<AirspaceKind, number>;
  chosen: readonly AirspaceKind[];
  onSet: (kinds: AirspaceKind[], on: boolean) => void;
}

function Group({ colours, name, kinds, counts, chosen, onSet }: GroupProps) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLInputElement>(null);
  const on = kinds.filter((kind) => chosen.includes(kind)).length;
  useEffect(() => {
    box.current!.indeterminate = on > 0 && on < kinds.length;
  });
  const amount = (list: AirspaceKind[]) =>
    count(list.reduce((sum, kind) => sum + (counts.get(kind) ?? 0), 0));
  return (
    <li>
      <div className="kind-group">
        <label>
          <input
            ref={box}
            type="checkbox"
            checked={on === kinds.length}
            onChange={() => onSet(kinds, on < kinds.length)}
          />
          {colours.map((group) => (
            <Swatch key={group} group={group} />
          ))}
          <span className="name">{name}</span>
          <span className="count">{amount(kinds)}</span>
        </label>
        <IconButton
          icon={open ? 'up' : 'down'}
          label={`Kinds in ${name}`}
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        />
      </div>
      {open && (
        <ul className="kind-list">
          {kinds.map((kind) => (
            <li key={kind}>
              <label>
                <input
                  type="checkbox"
                  checked={chosen.includes(kind)}
                  onChange={(event) => onSet([kind], event.target.checked)}
                />
                <span className="name">{kindName(kind)}</span>
                <span className="count">{amount([kind])}</span>
              </label>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

const CLASSES = ['A', 'B', 'C', 'D', 'E', 'F', 'G', null];

/** Nothing pressed means all, as with every other filter. */
export function Classes() {
  const viewer = useViewer();
  const { classes: chosen } = useStateKey('aero');
  const { classes: counts } = useAero().counts();
  const toggle = (icaoClass: string | null) => {
    const list = chosen ?? [];
    const next = list.includes(icaoClass)
      ? list.filter((entry) => entry !== icaoClass)
      : [...list, icaoClass];
    // In the order of the alphabet, for the texts.
    setAero(viewer, { classes: next.length > 0 ? CLASSES.filter((entry) => next.includes(entry)) : null });
  };
  return (
    <>
      <div className="segments classes" role="group" aria-label="Classes">
        {CLASSES.map((icaoClass) => {
          const amount = counts.get(icaoClass) ?? 0;
          const pressed = chosen?.includes(icaoClass) ?? false;
          return (
            <button
              key={className(icaoClass)}
              type="button"
              aria-pressed={pressed}
              disabled={amount === 0 && !pressed}
              title={`${icaoClass ? `Class ${icaoClass}` : 'Without a class'}: ${count(amount)}`}
              onClick={() => toggle(icaoClass)}
            >
              {className(icaoClass)}
            </button>
          );
        })}
      </div>
      {chosen && (
        <p className="hint">
          <button type="button" className="quiet" onClick={() => setAero(viewer, { classes: null })}>
            Show all classes
          </button>
        </p>
      )}
    </>
  );
}
