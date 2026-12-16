import { useEffect, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';

export function PageActions({ active, children }: { active: boolean; children: ReactNode }) {
  const [target, setTarget] = useState<HTMLElement | null>(null);
  useEffect(() => { setTarget(document.getElementById('page-actions')); }, []);
  return active && target ? createPortal(children, target) : null;
}
