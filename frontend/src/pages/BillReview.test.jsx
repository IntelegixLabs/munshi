import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { createMemoryRouter, RouterProvider } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '../auth/AuthContext.jsx';
import { I18nProvider } from '../i18n/index.jsx';
import { routes } from '../router.jsx';

function json(status, body) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }));
}

const me = { username: 'lakshmi', role: 'owner', language: 'en', shop: { name: 'Lakshmi Kirana' } };

const bill = {
  id: 7,
  status: 'needs_review',
  title: null,
  bill_type: 'tax_invoice',
  supplier_name: 'Sharma Traders',
  bill_number: 'INV-9',
  bill_date: '2026-01-05',
  supplier_gstin: '27ABCDE1234F1Z5',
  buyer_gstin: null,
  taxable_value: '1000000.00',
  cgst: '90000.50',
  sgst: '90000.50',
  igst: null,
  round_off: null,
  bill_discount: null,
  other_charges: null,
  total: '1180001.00',
  file_url: '/api/v1/bills/7/file',
  lines: [
    { id: 1, name: 'Rice 25kg', quantity: '2.000', unit: 'bag', rate: '1250.00', amount: '2500.00', gst_rate: '5.00' },
    { id: 2, name: 'Oil', quantity: '1.500', unit: 'ltr', rate: '180.50', amount: '270.75', gst_rate: '12.00' },
  ],
  check_results: [
    { check: 'total_math', passed: false, skipped: false, reason_en: 'Total does not add up.', reason_hi: 'x' },
    { check: 'date', passed: true, skipped: false, reason_en: null, reason_hi: null },
  ],
  failed_checks: ['total_math'],
};

describe('bill review page', () => {
  let patches;
  let served;
  let posts;
  let postFails;

  function renderPage() {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const router = createMemoryRouter(routes, { initialEntries: ['/needs-a-look/7'] });
    render(
      <QueryClientProvider client={queryClient}>
        <I18nProvider>
          <AuthProvider>
            <RouterProvider router={router} />
          </AuthProvider>
        </I18nProvider>
      </QueryClientProvider>,
    );
  }

  beforeEach(() => {
    patches = [];
    served = bill;
    posts = [];
    postFails = false;
    sessionStorage.setItem('munshi.token', 'jwt-1');
    URL.createObjectURL = vi.fn(() => 'blob:bill');
    URL.revokeObjectURL = vi.fn();
    vi.stubGlobal(
      'fetch',
      vi.fn((url, init = {}) => {
        if (url === '/api/v1/auth/me') return json(200, me);
        if (url === '/api/v1/bills/7/preview') {
          return Promise.resolve(new Response('x', { status: 200, headers: { 'Content-Type': 'image/png' } }));
        }
        if (url === '/api/v1/bills/7' && init.method === 'PATCH') {
          const body = JSON.parse(init.body);
          patches.push(body);
          return json(200, { ...bill, ...body });
        }
        if (url === '/api/v1/bills/7/post' && init.method === 'POST') {
          const body = JSON.parse(init.body);
          posts.push(body);
          if (postFails) return json(409, { detail: { message: 'x', existing_bill_id: 3 } });
          return json(200, { ...served, status: 'posted' });
        }
        if (url === '/api/v1/bills/7/file') {
          return Promise.resolve(new Response('%PDF', { status: 200, headers: { 'Content-Type': 'application/pdf' } }));
        }
        if (url === '/api/v1/bills/7') return json(200, served);
        return json(404, {});
      }),
    );
    renderPage();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('shows amounts with Indian commas and decimals only when they are not zero', async () => {
    expect(await screen.findByText('₹10,00,000')).toBeInTheDocument(); // taxable value, no .00
    expect(screen.getAllByText('₹90,000.50')).toHaveLength(2); // CGST and SGST keep paise
    expect(screen.getByText('₹1,80,001')).toBeInTheDocument(); // total tax 180001.00
    expect(screen.getByText('₹11,80,001')).toBeInTheDocument(); // total
    expect(screen.queryByText(/\.00/)).not.toBeInTheDocument();
  });

  it('shows the items in a table with trimmed quantities and rates', async () => {
    await screen.findByText('Rice 25kg');
    const table = screen.getByRole('table');
    const rice = within(table).getByText('Rice 25kg').closest('tr');
    expect(rice).toHaveTextContent('2 bag');
    expect(rice).toHaveTextContent('₹1,250');
    expect(rice).toHaveTextContent('5%');
    expect(rice).toHaveTextContent('₹2,500');
    const oil = within(table).getByText('Oil').closest('tr');
    expect(oil).toHaveTextContent('1.50 ltr');
    expect(oil).toHaveTextContent('₹180.50');
    expect(oil).toHaveTextContent('₹270.75');
  });

  it('never shows a raw translation key, and says "Not read" for details the bill did not have', async () => {
    await screen.findByText('Rice 25kg');
    expect(document.body.textContent).not.toMatch(/\breview\.[a-zA-Z]+/);
    expect(document.body.textContent).not.toMatch(/\b(?:field|line|scan|books)\.[a-z_]+/);
    expect(screen.getByText('Not read')).toBeInTheDocument(); // buyer GSTIN
    expect(screen.getByText('Total does not add up.')).toBeInTheDocument();
  });

  it('lists every bill type with a check on the selected one and saves a new choice', async () => {
    await screen.findByText('Rice 25kg');
    const selected = screen.getByRole('button', { name: 'Tax invoice (GST)' });
    expect(selected).toHaveAttribute('aria-pressed', 'true');
    expect(selected.querySelector('svg')).not.toBeNull();
    const other = screen.getByRole('button', { name: 'Kacha bill (no GST)' });
    expect(other).toHaveAttribute('aria-pressed', 'false');
    expect(other.querySelector('svg')).toBeNull();
    expect(screen.getByRole('button', { name: 'Bill of supply' })).toBeInTheDocument();

    fireEvent.click(other);
    await waitFor(() => expect(patches).toEqual([{ bill_type: 'kacha' }]));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Kacha bill (no GST)' })).toHaveAttribute('aria-pressed', 'true'));
  });

  it('loads the private bill image with the token and has no Back link', async () => {
    const image = await screen.findByRole('img', { name: 'Photo of bill #7' });
    expect(image).toHaveAttribute('src', 'blob:bill');
    const call = fetch.mock.calls.find(([url]) => url === '/api/v1/bills/7/preview');
    expect(call[1].headers.Authorization).toBe('Bearer jwt-1');
    // One picture is enough: the whole file is never downloaded for the screen.
    expect(fetch.mock.calls.some(([url]) => url === '/api/v1/bills/7/file')).toBe(false);
    expect(screen.queryByText(/Back/)).not.toBeInTheDocument();
  });

  it('posts a bill that fails checks only after the owner gives a reason', async () => {
    await screen.findByText('Rice 25kg');
    fireEvent.click(screen.getByRole('button', { name: 'Post' }));
    expect(posts).toHaveLength(0); // nothing is sent yet
    expect(await screen.findByText('1 checks failed. Post this bill anyway?')).toBeInTheDocument();

    const confirm = screen.getByRole('button', { name: 'Post anyway' });
    expect(confirm).toBeDisabled(); // a reason is needed
    fireEvent.change(screen.getByLabelText('Why is this bill fine to post?'), {
      target: { value: 'Checked against the paper bill' },
    });
    fireEvent.click(confirm);
    await waitFor(() =>
      expect(posts).toEqual([{ override: [{ check: 'total_math', reason: 'Checked against the paper bill' }] }]),
    );
  });

  it('posts a clean bill straight away, with no override', async () => {
    cleanup();
    served = { ...bill, can_post: true, failed_checks: [], check_results: [] };
    renderPage();
    await screen.findByText('Rice 25kg');
    fireEvent.click(screen.getByRole('button', { name: 'Post' }));
    await waitFor(() => expect(posts).toEqual([{}]));
  });

  it('says which bill a duplicate clashes with instead of a generic error', async () => {
    cleanup();
    served = { ...bill, can_post: true, failed_checks: [], check_results: [] };
    postFails = true;
    renderPage();
    await screen.findByText('Rice 25kg');
    fireEvent.click(screen.getByRole('button', { name: 'Post' }));
    expect(await screen.findByText(/clashes with another bill \(#3\)/)).toBeInTheDocument();
    expect(screen.queryByText(/Something went wrong/)).not.toBeInTheDocument();
  });

  it('tags a camera bill and has no download link', async () => {
    cleanup();
    served = { ...bill, source: 'camera', file_kind: 'image' };
    renderPage();
    expect(await screen.findByText('Camera')).toBeInTheDocument();
    expect(screen.queryByText('Upload')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Download/ })).not.toBeInTheDocument();
  });

  it('tags an uploaded PDF, shows its first-page picture and downloads the PDF on request', async () => {
    cleanup();
    served = { ...bill, source: 'upload', file_kind: 'pdf' };
    renderPage();
    expect(await screen.findByText('Upload')).toBeInTheDocument();
    expect(await screen.findByRole('img', { name: 'Photo of bill #7' })).toBeInTheDocument();
    // The PDF is only fetched when the button is pressed.
    expect(fetch.mock.calls.some(([url]) => url === '/api/v1/bills/7/file')).toBe(false);

    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    fireEvent.click(await screen.findByRole('button', { name: 'Download PDF' }));
    await waitFor(() => expect(click).toHaveBeenCalledTimes(1));
    const call = fetch.mock.calls.find(([url]) => url === '/api/v1/bills/7/file');
    expect(call[1].headers.Authorization).toBe('Bearer jwt-1');
    click.mockRestore();
  });
});
