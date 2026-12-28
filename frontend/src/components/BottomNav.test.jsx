import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { createMemoryRouter, RouterProvider } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { I18nProvider } from '../i18n/index.jsx';
import BottomNav from './BottomNav.jsx';

function renderNav(path = '/') {
  const router = createMemoryRouter(
    [{ path: '*', element: <BottomNav /> }],
    { initialEntries: [path] },
  );
  return render(
    <I18nProvider>
      <RouterProvider router={router} />
    </I18nProvider>,
  );
}

describe('BottomNav', () => {
  afterEach(cleanup);

  it('is a rounded-full bar holding three rounded-full icon buttons and no visible text', () => {
    renderNav();
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    expect(nav).toHaveClass('rounded-full');
    const links = within(nav);
    for (const name of ['Today', 'Scan', 'Books']) {
      const link = links.getByRole('link', { name });
      expect(link).toHaveClass('rounded-full');
      expect(link.textContent).toBe('');
      expect(link.querySelector('svg')).not.toBeNull();
    }
    expect(nav.textContent).toBe('');
  });

  it('shows the current page with a blue-50 background and blue-500 icon', () => {
    renderNav('/books');
    expect(screen.getByRole('link', { name: 'Books' })).toHaveClass('bg-blue-50', 'text-blue-500');
    expect(screen.getByRole('link', { name: 'Today' })).not.toHaveClass('bg-blue-50');
    expect(screen.getByRole('link', { name: 'Today' })).not.toHaveClass('text-blue-500');
  });

  it('draws Scan as a gradient blue button with white icon', () => {
    renderNav('/books');
    const scan = screen.getByRole('link', { name: 'Scan' });
    expect(scan).toHaveClass('bg-gradient-to-br', 'from-blue-400', 'to-blue-600', 'text-white');
    // Same width and height, with rounded-full, makes it a circle.
    expect(scan).toHaveClass('w-12', 'h-12', 'rounded-full');
  });

  it('starts a ripple inside Scan on press and removes it once the animation is over', () => {
    vi.useFakeTimers();
    try {
      renderNav();
      const scan = screen.getByRole('link', { name: 'Scan' });
      expect(scan.querySelector('.animate-ripple')).toBeNull();
      fireEvent.pointerDown(scan, { clientX: 10, clientY: 10 });
      const ripple = scan.querySelector('.animate-ripple');
      expect(ripple).not.toBeNull();
      expect(ripple).toHaveClass('rounded-full');
      expect(scan).toHaveClass('overflow-hidden'); // the ripple never spills outside the button

      act(() => vi.advanceTimersByTime(400));
      expect(scan.querySelector('.animate-ripple')).not.toBeNull(); // still playing
      act(() => vi.advanceTimersByTime(500));
      expect(scan.querySelector('.animate-ripple')).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it('ripples from the centre when Scan is pressed with the keyboard', () => {
    renderNav();
    const scan = screen.getByRole('link', { name: 'Scan' });
    fireEvent.click(scan, { detail: 0 });
    expect(scan.querySelector('.animate-ripple')).not.toBeNull();
  });

  it('adds no ripple to Today or Books', () => {
    renderNav();
    fireEvent.pointerDown(screen.getByRole('link', { name: 'Today' }));
    fireEvent.pointerDown(screen.getByRole('link', { name: 'Books' }));
    expect(document.querySelector('.animate-ripple')).toBeNull();
  });
});
