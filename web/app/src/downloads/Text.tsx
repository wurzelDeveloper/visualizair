import { useState, type ReactNode } from 'react';
import { safeAddress, withAddresses } from './request';

/** A text of a source, in which addresses can be clicked. */
export function Text({ children }: { children: string }) {
  return withAddresses(children).map(({ text, href }, i) =>
    href ? (
      <Outside key={i} href={href}>
        {text}
      </Outside>
    ) : (
      text
    ),
  );
}

/** A link to somebody else, in a new tab that learns nothing of this one. Only the text if it is no safe address. */
export function Outside(props: { href: string; className?: string; children: ReactNode }) {
  const address = safeAddress(props.href);
  if (!address) return props.children;
  return (
    <a href={address.href} className={props.className} target="_blank" rel="noopener noreferrer">
      {props.children}
    </a>
  );
}

/** Something to type in a terminal. */
export function Command({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <p className="command">
      <code>{text}</code>
      <button
        type="button"
        className="quiet"
        onClick={() => void navigator.clipboard.writeText(text).then(() => setCopied(true))}
      >
        {copied ? 'Copied' : 'Copy'}
      </button>
    </p>
  );
}
