import { useEffect, useRef, useState, type ReactNode } from 'react';
import type { FolderAnswer } from '@visualizair/sdk';
import { useServices } from '../hooks';
import { Icon } from '../ui/Icon';
import { chosenText, fileCalled, sizeText, splitPath, typedPath } from './request';

interface FileChooserProps {
  /** What can be chosen, and what becomes of it. */
  hint: ReactNode;
  /** Whether a folder can be used as a whole. */
  wholeFolder: boolean;
  busy: boolean;
  /** Why the chosen files could not be read. */
  mistake: string | null;
  /** Other files are chosen now, or another folder. */
  onChange: () => void;
  onChoose: (paths: string[]) => void;
}

/** Folders and files on the computer of the server. A path can also be typed. */
export function FileChooser({ hint, wholeFolder, busy, mistake, onChange, onChoose }: FileChooserProps) {
  const { imports } = useServices();
  const [folder, setFolder] = useState<FolderAnswer | null>(null);
  const [path, setPath] = useState('');
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set());
  const [problem, setProblem] = useState<string | null>(null);
  const latest = useRef(0);
  /** Since the last look at a folder. Its answer must not take away what somebody types, or has marked to replace it. */
  const typed = useRef(false);
  const list = useRef<HTMLUListElement>(null);

  const show = (answer: FolderAnswer, files: string[] = []) => {
    if (folder) onChange();
    setFolder(answer);
    if (!typed.current) setPath(answer.path);
    setChosen(new Set(files));
    setProblem(null);
    if (list.current) list.current.scrollTop = 0;
  };
  const go = async (wanted?: string) => {
    const mine = ++latest.current;
    typed.current = false;
    try {
      const answer = await imports.files(wanted);
      if (mine === latest.current) show(answer);
    } catch (error) {
      // Perhaps the path of a file was typed.
      const { folder: around, name } = splitPath(wanted ?? '');
      const answer = name ? await imports.files(around).catch(() => null) : null;
      if (mine !== latest.current) return;
      const file = answer && fileCalled(answer.files, name);
      if (answer && file) show(answer, [file.path]);
      else setProblem(error instanceof Error ? error.message : String(error));
    }
  };
  useEffect(() => void go(), []);

  const toggle = (file: string) => {
    const next = new Set(chosen);
    if (!next.delete(file)) next.add(file);
    setChosen(next);
    onChange();
  };
  const places = imports.settings.folders.filter((place) => place !== folder?.path);
  return (
    <>
      <p>{hint}</p>
      <form
        className="path-line"
        onSubmit={(event) => {
          event.preventDefault();
          void go(typedPath(path));
        }}
      >
        <input
          type="text"
          aria-label="Path of a folder or file"
          spellCheck={false}
          autoComplete="off"
          value={path}
          onFocus={() => (typed.current = true)}
          onBlur={() => setPath((now) => now || (folder?.path ?? ''))}
          onChange={(event) => {
            typed.current = true;
            setPath(event.target.value);
          }}
        />
        <button type="submit">Go there</button>
      </form>
      {problem && (
        <p className="mistake" role="alert">
          {problem}
        </p>
      )}
      <ul className="file-list scroll" ref={list} aria-label="Folders and files">
        {folder?.parent && (
          <li>
            <button type="button" onClick={() => void go(folder.parent!)}>
              <Icon name="up" />
              <span className="name">Folder above</span>
            </button>
          </li>
        )}
        {!folder?.parent &&
          places.map((place) => (
            <li key={place}>
              <button type="button" onClick={() => void go(place)}>
                <Icon name="folder" />
                <span className="name">{place}</span>
              </button>
            </li>
          ))}
        {folder?.folders.map((entry) => (
          <li key={entry.path}>
            <button type="button" onClick={() => void go(entry.path)}>
              <Icon name="folder" />
              <span className="name">{entry.name}</span>
            </button>
          </li>
        ))}
        {folder?.files.map((file) => (
          <li key={file.path}>
            <label>
              <input type="checkbox" checked={chosen.has(file.path)} onChange={() => toggle(file.path)} />
              <span className="name">{file.name}</span>
              <span className="hint">{sizeText(file.bytes)}</span>
            </label>
          </li>
        ))}
        {folder && folder.files.length + folder.folders.length === 0 && (
          <li className="hint nothing-here">Nothing here that could be imported.</li>
        )}
        {folder?.truncated && (
          <li className="hint nothing-here">
            There is more in this folder. Type the path of what is missing.
          </li>
        )}
      </ul>
      {mistake && (
        <p className="mistake" role="alert">
          {mistake}
        </p>
      )}
      <footer>
        <span className="hint">
          {busy
            ? 'Looking at the files…'
            : folder && chosen.size > 0
              ? chosenText(folder, chosen)
              : wholeFolder
                ? 'Tick files, or use the whole folder.'
                : 'Tick one or more files.'}
        </span>
        <span className="spacer" />
        {wholeFolder && (
          <button
            type="button"
            className={chosen.size === 0 ? undefined : 'quiet'}
            disabled={busy || !folder}
            onClick={() => onChoose([folder!.path])}
          >
            Use whole folder
          </button>
        )}
        <button
          type="button"
          className="primary"
          disabled={busy || chosen.size === 0}
          onClick={() => onChoose([...chosen])}
        >
          Continue
        </button>
      </footer>
    </>
  );
}
