import type { PluginInfo, PluginProblem } from './types.ts';

/** The first ones say what is wrong; the rest usually follows from them. */
const MOST = 20;

/** The folder of a plugin's web files, as it occurs in the addresses of a stack. */
const folderOf = ({ web }: PluginInfo): string | null => web && web.slice(0, web.lastIndexOf('/') + 1);

/** The plugin in whose code an error occurred. */
export function pluginOf(error: unknown, plugins: readonly PluginInfo[]): PluginInfo | undefined {
  const stacks = stacksOf(error);
  return plugins.find((plugin) => {
    const folder = folderOf(plugin);
    return folder !== null && stacks.includes(folder);
  });
}

/** `what` says in what the plugin failed: 'Layer "bubbles"'. File and line are those of the plugin's code. */
export function problemOf(plugin: PluginInfo, error: unknown, what?: string): PluginProblem {
  const stack = stacksOf(error);
  const place = placeIn(stack, folderOf(plugin));
  const message = messageOf(error);
  return {
    plugin: plugin.id,
    message: what ? `${what}: ${message}` : message,
    file: place && `web/${place.file}`,
    line: place && place.line,
    detail: stack || null,
    hint: false,
  };
}

/** deck.gl wraps an error in another one with a longer message. The inner one is that of the plugin. */
const innermost = (error: unknown): unknown =>
  error instanceof Error && error.cause instanceof Error ? innermost(error.cause) : error;

export function messageOf(error: unknown): string {
  const inner = innermost(error);
  const text = inner instanceof Error ? inner.message || inner.name : String(inner);
  return text.length > 500 ? `${text.slice(0, 500)} ...` : text;
}

function stacksOf(error: unknown): string {
  const inner = innermost(error);
  return inner instanceof Error ? (inner.stack ?? '') : '';
}

function placeIn(stack: string, folder: string | null): { file: string; line: number } | null {
  const at = folder === null ? -1 : stack.indexOf(folder);
  if (at < 0) return null;
  const match = /^([^\s:?)]+)[^\s:]*:(\d+)/.exec(stack.slice(at + folder!.length));
  return match && { file: decodeURIComponent(match[1]!), line: Number(match[2]) };
}

/** Problems of the page, each one once. */
export class Problems {
  /** `source`: the layer or panel that it came from, if it is known. */
  private entries: { problem: PluginProblem; source: string | null }[] = [];

  /** False if it is known already. */
  add(problem: PluginProblem, source: string | null = null): boolean {
    const known = this.entries.filter((entry) => entry.problem.plugin === problem.plugin);
    if (known.length >= MOST || known.some((entry) => entry.problem.message === problem.message))
      return false;
    this.entries.push({ problem, source });
    return true;
  }

  forget(plugin: string): void {
    this.entries = this.entries.filter(({ problem }) => problem.plugin !== plugin);
  }

  /** What went wrong in something that is gone. False if there was nothing. */
  forgetSource(wanted: string): boolean {
    const { length } = this.entries;
    this.entries = this.entries.filter(({ source }) => source !== wanted);
    return this.entries.length < length;
  }

  get all(): PluginProblem[] {
    return this.entries.map(({ problem }) => problem);
  }
}
