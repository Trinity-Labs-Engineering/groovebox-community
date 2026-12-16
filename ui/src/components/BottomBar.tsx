import { useState, type ReactNode } from 'react';
import { Info, SkipBack, X } from 'lucide-react';

import { useTransport } from './TransportContext';
import type { Page } from '../types';

export function BottomBar({ children, status, page = 'manager' }: { children: ReactNode; status?: ReactNode; page?: Page }) {
  const { trigger } = useTransport();
  const [open, setOpen] = useState(false);
  return <footer className="bottom-navigation">
    <button className="bar-end" aria-label="Rewind all instruments" onClick={() => trigger(page, 'rewind')}><SkipBack size={26} /></button>
    <div className="bottom-actions">{children}</div>
    <button className="bar-end status-toggle" aria-label="Show page status" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? <X size={26} /> : <Info size={26} />}</button>
    {open && status ? <div className="bottom-status" role="status">{status}</div> : <span className="visually-hidden" role="status">{status}</span>}
  </footer>;
}
