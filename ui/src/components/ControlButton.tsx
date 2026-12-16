import type { ButtonHTMLAttributes, ReactNode } from 'react';

interface ControlButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  icon?: ReactNode;
  active?: boolean;
  danger?: boolean;
  compact?: boolean;
}

export function ControlButton({ icon, active, danger, compact, className = '', children, ...props }: ControlButtonProps) {
  return (
    <button
      className={`control-button ${active ? 'active' : ''} ${danger ? 'danger' : ''} ${compact ? 'compact' : ''} ${className}`}
      {...props}
    >
      {icon}
      <span>{children}</span>
    </button>
  );
}
