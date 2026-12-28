import { isAbort } from '../api.ts';

interface Entry {
  promise: Promise<unknown>;
  controller: AbortController;
  /** null: on its way. */
  result: { value: unknown } | { error: unknown } | null;
}

/** What was asked for from the server, by name: each thing once, and only as long as it is needed. */
export class Loads {
  private readonly entries = new Map<string, Entry>();
  private readonly onChange: () => void;
  private readonly onError: (error: unknown, name: string) => void;

  constructor(onChange: () => void, onError: (error: unknown, name: string) => void) {
    this.onChange = onChange;
    this.onError = onError;
  }

  /** The thing itself, or null while it is on its way. After an error it is null until `retry`. */
  get<T>(name: string, load: (signal: AbortSignal) => Promise<T>): T | null {
    const { result } = this.entry(name, load);
    return result && 'value' in result ? (result.value as T) : null;
  }

  load<T>(name: string, load: (signal: AbortSignal) => Promise<T>): Promise<T> {
    return this.entry(name, load).promise as Promise<T>;
  }

  get isBusy(): boolean {
    return [...this.entries.values()].some(({ result }) => result === null);
  }

  /** Forgets what is not in `names`. */
  keep(names: ReadonlySet<string>): void {
    for (const [name, { controller }] of this.entries) {
      if (names.has(name)) continue;
      controller.abort();
      this.entries.delete(name);
    }
  }

  retry(): void {
    for (const [name, { result }] of this.entries) if (result && 'error' in result) this.entries.delete(name);
  }

  private entry<T>(name: string, load: (signal: AbortSignal) => Promise<T>): Entry {
    let entry = this.entries.get(name);
    if (entry) return entry;
    const controller = new AbortController();
    const made: Entry = { promise: load(controller.signal), controller, result: null };
    this.entries.set(name, (entry = made));
    made.promise.then(
      (value) => {
        made.result = { value };
        if (this.entries.get(name) === made) this.onChange();
      },
      (error: unknown) => {
        made.result = { error };
        if (this.entries.get(name) !== made || isAbort(error)) return;
        this.onError(error, name);
        this.onChange();
      },
    );
    return entry;
  }
}
