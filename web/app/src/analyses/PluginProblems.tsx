import { Icon } from '../ui/Icon';
import { usePlugins } from './hooks';
import { Traceback } from './ResultCard';
import './analyses.css';

/** The end of a path: enough to know the file, and it fits into the line. */
const shortPath = (path: string, parts: number) => path.split(/[\\/]/).slice(-parts).join('/');

/** What is wrong with plugins, for whoever writes them: where it is, and the way there. */
export function PluginProblems() {
  const problems = usePlugins().problems.filter(({ hint }) => !hint);
  if (problems.length === 0) return null;
  return (
    <ul className="plugin-problems" aria-label="Problems of plugins">
      {problems.map(({ plugin, message, file, line, detail }, i) => (
        <li key={i} role="alert">
          <Icon name="warning" />
          <div>
            <p>
              {!message.includes(plugin) && <strong title={plugin}>{shortPath(plugin, 1)} </strong>}
              {message}
            </p>
            {file && (
              <p className="hint path" title={file}>
                {shortPath(file, 2)}
                {line !== null && `, line ${line}`}
              </p>
            )}
            <Traceback text={detail} />
          </div>
        </li>
      ))}
    </ul>
  );
}
