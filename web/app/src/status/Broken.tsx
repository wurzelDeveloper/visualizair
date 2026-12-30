import { Component, type ReactNode } from 'react';
import { startOver } from '../reload';
import { Welcome } from './Welcome';

/**
 * Stands in the place of a page that has failed while it was drawn. What was kept may be the reason, and then the page
 * would fail at every start, and nobody could reach **Start fresh** in it.
 */
export class Broken extends Component<{ children: ReactNode }, { error: unknown }> {
  override state = { error: null as unknown };

  static getDerivedStateFromError(error: unknown) {
    return { error: error ?? new Error('unknown') };
  }

  override render(): ReactNode {
    const { error } = this.state;
    if (error === null) return this.props.children;
    return (
      <main className="stage">
        <Welcome title="The page could not go on">
          <p>
            What it was about to show made it fail. It can begin again without filters, colours and analyses.
          </p>
          <button type="button" onClick={startOver}>
            Start fresh
          </button>
          <p>
            Saved views stay. If this does not help, end the server and start it with{' '}
            <code>visualizair serve --fresh</code>.
          </p>
          <p className="hint">{error instanceof Error ? error.message : String(error)}</p>
        </Welcome>
      </main>
    );
  }
}
