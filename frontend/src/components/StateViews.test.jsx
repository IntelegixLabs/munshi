import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { I18nProvider } from '../i18n/index.jsx';
import { ApiError } from '../api/client.js';
import { EmptyState, ErrorState, LoadingState } from './StateViews.jsx';

const wrap = (ui) => render(<I18nProvider>{ui}</I18nProvider>);

describe('StateViews', () => {
  it('shows a loading status', () => {
    wrap(<LoadingState />);
    expect(screen.getByRole('status')).toHaveTextContent('Loading…');
  });

  it('shows the empty message', () => {
    wrap(<EmptyState message="No bills yet" />);
    expect(screen.getByText('No bills yet')).toBeInTheDocument();
  });

  it('shows a translated error and calls retry', () => {
    const onRetry = vi.fn();
    wrap(<ErrorState error={new ApiError('network')} onRetry={onRetry} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Could not reach the server');
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it('shows the error in Hindi when Hindi is selected', () => {
    sessionStorage.setItem('munshi.language', 'hi');
    wrap(<ErrorState error={new ApiError('server', 500)} onRetry={() => {}} />);
    expect(screen.getByRole('button', { name: 'फिर कोशिश करें' })).toBeInTheDocument();
  });
});
