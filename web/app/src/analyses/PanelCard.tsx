import { useEffect, useId, useRef } from 'react';
import type { PanelInfo } from '@visualizair/sdk';
import { useViewer } from '../hooks';
import { IconButton } from '../ui/controls';

interface PanelCardProps {
  info: PanelInfo;
  isNew: boolean;
  onClose: () => void;
}

/** A panel that a plugin fills. */
export function PanelCard({ info, isNew, onClose }: PanelCardProps) {
  const { plugins } = useViewer();
  const id = useId();
  const place = useRef<HTMLDivElement>(null);
  const { plugin, panel, title } = info;
  useEffect(() => plugins.mountPanel(plugin, panel, place.current!), [plugins, plugin, panel]);
  const card = useRef<HTMLElement>(null);
  useEffect(() => {
    if (isNew) card.current!.scrollIntoView();
  }, [isNew]);
  return (
    <section ref={card} className="section panel-card" aria-labelledby={id}>
      <header>
        <h3 id={id}>{title}</h3>
        <IconButton icon="close" label={`Close ${title}`} onClick={onClose} />
      </header>
      <div className="plugin-panel" ref={place} />
    </section>
  );
}
