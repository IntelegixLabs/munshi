import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { createMemoryRouter, RouterProvider } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from './auth/AuthContext.jsx';
import { I18nProvider } from './i18n/index.jsx';
import { routes } from './router.jsx';
import { getToken } from './lib/session.js';

function json(status, body) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }));
}

function renderApp(path = '/') {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter(routes, { initialEntries: [path] });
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

const me = { username: 'lakshmi', role: 'owner', language: 'en', shop: { name: 'Lakshmi Kirana' } };

describe('app shell', () => {
  let calls;

  beforeEach(() => {
    calls = [];
    vi.stubGlobal(
      'fetch',
      vi.fn((url, init = {}) => {
        calls.push({ url, method: init.method ?? 'GET', body: init.body, headers: init.headers });
        if (url === '/api/v1/auth/login') {
          const { password } = JSON.parse(init.body);
          return password === 'right' ? json(200, { access_token: 'jwt-1', token_type: 'bearer' }) : json(401, { detail: 'x' });
        }
        if (url === '/api/v1/auth/me' && init.method === 'PATCH') {
          const body = JSON.parse(init.body);
          if (body.username === 'taken') return json(409, { detail: 'x' });
          if (body.current_password === 'wrong') return json(400, { detail: 'x' });
          return json(200, {
            ...me,
            username: body.username ?? me.username,
            shop: { ...me.shop, name: body.shop_name ?? me.shop.name },
          });
        }
        if (url === '/api/v1/auth/me') return json(200, me);
        if (url === '/api/v1/auth/me/language') return json(200, { ...me, language: JSON.parse(init.body).language });
        return json(404, {});
      }),
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('sends a signed-out user to the login page', async () => {
    renderApp('/books');
    expect(await screen.findByRole('heading', { name: 'Sign in to Munshi' })).toBeInTheDocument();
  });

  it('shows one message for wrong credentials', async () => {
    renderApp('/login');
    fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'lakshmi' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'wrong' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Wrong username or password.');
    expect(getToken()).toBeNull();
  });

  it('signs in, keeps the token in sessionStorage and shows Today, Scan and Books in the bottom bar', async () => {
    renderApp('/login');
    fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'lakshmi' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'right' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));

    const nav = await screen.findByRole('navigation', { name: 'Main navigation' });
    expect(getToken()).toBe('jwt-1');
    // The bar shows icons only; each link keeps its name as aria-label.
    const links = Array.from(nav.querySelectorAll('a'));
    expect(links.map((a) => a.getAttribute('aria-label'))).toEqual(['Today', 'Scan', 'Books']);
    expect(links.every((a) => a.textContent === '')).toBe(true);
  });

  describe('scan page camera', () => {
    const setMediaDevices = (value) =>
      Object.defineProperty(navigator, 'mediaDevices', { value, configurable: true });

    afterEach(() => {
      delete navigator.mediaDevices;
    });

    it('opens a full-screen camera with Close, Recent bills, capture and Upload buttons', async () => {
      const stop = vi.fn();
      setMediaDevices({ getUserMedia: vi.fn(() => Promise.resolve({ getTracks: () => [{ stop }] })) });
      sessionStorage.setItem('munshi.token', 'jwt-1');
      renderApp('/scan');
      await waitFor(() => expect(screen.getByRole('button', { name: 'Take a photo' })).toBeEnabled());
      expect(navigator.mediaDevices.getUserMedia).toHaveBeenCalledTimes(1);
      expect(screen.getByRole('dialog')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Close camera' })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Upload from device' })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Recent bills' })).toBeInTheDocument();
      expect(screen.queryByText('Camera permission denied')).not.toBeInTheDocument();
    });

    describe('after taking a photo', () => {
      let posts;
      let polls;
      let titles; // bodies sent to PATCH /bills/7/title
      let deletes; // DELETE /bills/7 calls
      let finalBill; // what GET /bills/7 returns once reading is done

      const goodBill = {
        id: 7,
        status: 'posted',
        title: null,
        supplier_name: 'Sharma Traders',
        bill_number: 'INV-9',
        bill_date: '2026-01-05',
        taxable_value: '1000.00',
        cgst: '90.00',
        sgst: '90.00',
        igst: null,
        total: '1180.00',
        lines: [{}],
        failed_checks: [],
        failure_message: null,
      };
      const emptyBill = {
        ...goodBill,
        status: 'needs_review',
        supplier_name: null,
        bill_number: null,
        bill_date: null,
        taxable_value: null,
        cgst: null,
        sgst: null,
        total: null,
        lines: [],
      };

      // Takes a photo, presses Continue and waits for the result screen.
      async function takeAndSend() {
        sessionStorage.setItem('munshi.token', 'jwt-1');
        renderApp('/scan');
        await waitFor(() => expect(screen.getByRole('button', { name: 'Take a photo' })).toBeEnabled());
        fireEvent.click(screen.getByRole('button', { name: 'Take a photo' }));
        fireEvent.click(await screen.findByRole('button', { name: 'Continue' }));
        await screen.findByLabelText('Bill title', {}, { timeout: 5000 });
      }

      beforeEach(() => {
        posts = [];
        polls = 0;
        titles = [];
        deletes = 0;
        finalBill = goodBill;
        setMediaDevices({ getUserMedia: vi.fn(() => Promise.resolve({ getTracks: () => [{ stop: vi.fn() }] })) });
        // jsdom has no camera frames, canvas or object URLs, so stand in for them.
        Object.defineProperty(HTMLVideoElement.prototype, 'videoWidth', { get: () => 640, configurable: true });
        Object.defineProperty(HTMLVideoElement.prototype, 'videoHeight', { get: () => 480, configurable: true });
        vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({ drawImage: vi.fn() });
        vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation((callback) =>
          callback(new Blob(['x'], { type: 'image/jpeg' })),
        );
        URL.createObjectURL = vi.fn(() => 'blob:photo');
        URL.revokeObjectURL = vi.fn();
        const baseFetch = globalThis.fetch;
        vi.stubGlobal(
          'fetch',
          vi.fn((url, init = {}) => {
            if (url === '/api/v1/bills' && init.method === 'POST') {
              posts.push(init.body);
              return json(201, { bills: [{ id: 7, status: 'processing' }], errors: [] });
            }
            if (url === '/api/v1/bills/7/title' && init.method === 'PATCH') {
              titles.push(JSON.parse(init.body));
              return json(200, { ...finalBill, title: JSON.parse(init.body).title });
            }
            if (url === '/api/v1/bills/7' && init.method === 'DELETE') {
              deletes += 1;
              return Promise.resolve(new Response(null, { status: 204 }));
            }
            if (url === '/api/v1/bills/7') {
              polls += 1;
              if (polls === 1) return json(200, { id: 7, status: 'processing', lines: [], failed_checks: [] });
              return json(200, finalBill);
            }
            return baseFetch(url, init);
          }),
        );
      });

      afterEach(() => {
        vi.restoreAllMocks();
        delete HTMLVideoElement.prototype.videoWidth;
        delete HTMLVideoElement.prototype.videoHeight;
      });

      it('previews the photo and sends nothing until Continue; Reject goes back to the camera', async () => {
        sessionStorage.setItem('munshi.token', 'jwt-1');
        renderApp('/scan');
        await waitFor(() => expect(screen.getByRole('button', { name: 'Take a photo' })).toBeEnabled());
        fireEvent.click(screen.getByRole('button', { name: 'Take a photo' }));

        expect(await screen.findByRole('img', { name: 'Photo of the bill' })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Continue' })).toBeInTheDocument();
        expect(posts).toHaveLength(0);

        fireEvent.click(screen.getByRole('button', { name: 'Reject' }));
        await waitFor(() => expect(screen.queryByRole('img', { name: 'Photo of the bill' })).not.toBeInTheDocument());
        expect(posts).toHaveLength(0);
        expect(screen.getByRole('button', { name: 'Take a photo' })).toBeInTheDocument();
      });

      it('sends the photo on Continue, shows Reading the bill…, then the details with the detected title', async () => {
        sessionStorage.setItem('munshi.token', 'jwt-1');
        renderApp('/scan');
        await waitFor(() => expect(screen.getByRole('button', { name: 'Take a photo' })).toBeEnabled());
        fireEvent.click(screen.getByRole('button', { name: 'Take a photo' }));
        fireEvent.click(await screen.findByRole('button', { name: 'Continue' }));

        expect(await screen.findByText('Reading the bill…')).toBeInTheDocument();
        expect(posts).toHaveLength(1);
        expect(posts[0].get('files')).toBeInstanceOf(File);
        expect(posts[0].get('source')).toBe('camera');

        const title = await screen.findByLabelText('Bill title', {}, { timeout: 5000 });
        expect(title).toHaveValue('Sharma Traders'); // the detected name is the starting title
        expect(screen.getByText('INV-9')).toBeInTheDocument();
        expect(screen.queryByText('Reading the bill…')).not.toBeInTheDocument();
        expect(screen.queryByRole('button', { name: 'Save anyway' })).not.toBeInTheDocument();

        fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
        await waitFor(() => expect(screen.queryByLabelText('Bill title')).not.toBeInTheDocument());
        expect(titles).toEqual([{ title: 'Sharma Traders' }]);
        expect(deletes).toBe(0);
        expect(screen.getByRole('button', { name: 'Take a photo' })).toBeInTheDocument();
      }, 10000);

      it('saves the title the person typed instead of the detected one', async () => {
        await takeAndSend();
        fireEvent.change(screen.getByLabelText('Bill title'), { target: { value: '  My March bill ' } });
        fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
        await waitFor(() => expect(titles).toEqual([{ title: 'My March bill' }]));
      }, 10000);

      it('does not send a title when it is left empty, so the default Bill #n name is used', async () => {
        finalBill = { ...goodBill, supplier_name: null };
        await takeAndSend();
        expect(screen.getByLabelText('Bill title')).toHaveValue('');
        expect(screen.getByLabelText('Bill title')).toHaveAttribute('placeholder', 'Bill #7');
        fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
        await waitFor(() => expect(screen.queryByLabelText('Bill title')).not.toBeInTheDocument());
        expect(titles).toEqual([]);
        expect(deletes).toBe(0);
      }, 10000);

      it('offers Save anyway instead of Continue when nothing could be read, and keeps the bill only then', async () => {
        finalBill = emptyBill;
        await takeAndSend();
        expect(screen.getByText(/It has not been saved/)).toBeInTheDocument();
        expect(screen.queryByRole('button', { name: 'Continue' })).not.toBeInTheDocument();

        fireEvent.click(screen.getByRole('button', { name: 'Save anyway' }));
        await waitFor(() => expect(screen.queryByLabelText('Bill title')).not.toBeInTheDocument());
        expect(deletes).toBe(0);
        expect(titles).toEqual([]);
        expect(screen.getByRole('button', { name: 'Take a photo' })).toBeInTheDocument();
      }, 10000);

      it('treats a failed bill as unreadable and deletes it on Retake', async () => {
        finalBill = { ...goodBill, status: 'failed', supplier_name: null, bill_number: null, total: null, lines: [] };
        await takeAndSend();
        fireEvent.click(screen.getByRole('button', { name: 'Retake' }));
        await waitFor(() => expect(deletes).toBe(1));
        await waitFor(() => expect(screen.queryByLabelText('Bill title')).not.toBeInTheDocument());
        expect(screen.getByRole('button', { name: 'Take a photo' })).toBeInTheDocument();
      }, 10000);

      it('puts Retake on the left and Continue on the right for a valid bill, Save anyway for an unreadable one', async () => {
        await takeAndSend();
        const [retake, continueButton] = ['Retake', 'Continue'].map((name) => screen.getByRole('button', { name }));
        expect(retake.compareDocumentPosition(continueButton) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        cleanup();

        finalBill = emptyBill;
        polls = 0;
        await takeAndSend();
        const [retake2, saveAnyway] = ['Retake', 'Save anyway'].map((name) => screen.getByRole('button', { name }));
        expect(retake2.compareDocumentPosition(saveAnyway) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      }, 15000);

      it('Retake on a valid bill that still needs a look deletes it; a posted bill stays', async () => {
        finalBill = { ...goodBill, status: 'needs_review', failed_checks: ['total_math'] };
        await takeAndSend();
        fireEvent.click(screen.getByRole('button', { name: 'Retake' }));
        await waitFor(() => expect(deletes).toBe(1));
        await waitFor(() => expect(screen.queryByLabelText('Bill title')).not.toBeInTheDocument());
        cleanup();

        finalBill = goodBill; // posted: the server will not delete it
        polls = 0;
        await takeAndSend();
        fireEvent.click(screen.getByRole('button', { name: 'Retake' }));
        await waitFor(() => expect(screen.queryByLabelText('Bill title')).not.toBeInTheDocument());
        expect(deletes).toBe(1);
      }, 20000);

      it('deletes an unreadable bill that was neither saved nor retaken when the person leaves the page', async () => {
        finalBill = emptyBill;
        await takeAndSend();
        expect(deletes).toBe(0);
        cleanup(); // the page closes
        await waitFor(() => expect(deletes).toBe(1));
      }, 10000);

      it('keeps a readable bill when the person leaves the page', async () => {
        await takeAndSend();
        cleanup();
        await new Promise((resolve) => setTimeout(resolve, 50));
        expect(deletes).toBe(0);
      }, 10000);
    });

    it('closes the camera, stops it and goes to Today', async () => {
      const stop = vi.fn();
      setMediaDevices({ getUserMedia: vi.fn(() => Promise.resolve({ getTracks: () => [{ stop }] })) });
      sessionStorage.setItem('munshi.token', 'jwt-1');
      renderApp('/scan');
      fireEvent.click(await screen.findByRole('button', { name: 'Close camera' }));
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
      expect(stop).toHaveBeenCalled();
    });

    it('shows the denied card when the person refuses the camera', async () => {
      setMediaDevices({ getUserMedia: vi.fn(() => Promise.reject(new DOMException('no', 'NotAllowedError'))) });
      sessionStorage.setItem('munshi.token', 'jwt-1');
      renderApp('/scan');
      expect(await screen.findByText('Camera permission denied')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Upload from device' })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Recent bills' })).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Take a photo' })).not.toBeInTheDocument();
    });

    it('shows the denied card when the browser has no camera access at all', async () => {
      sessionStorage.setItem('munshi.token', 'jwt-1');
      renderApp('/scan');
      expect(await screen.findByText('Camera permission denied')).toBeInTheDocument();
    });
  });

  it('opens Notifications from the bell, with a Needs a look tab', async () => {
    sessionStorage.setItem('munshi.token', 'jwt-1');
    renderApp('/books');
    fireEvent.click(await screen.findByRole('link', { name: 'Notifications' }));
    expect(await screen.findByRole('heading', { name: 'Notifications' })).toBeInTheDocument();
    expect(screen.getByText('No notifications yet')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('link', { name: 'Needs a look' }));
    await waitFor(() => expect(calls.some((c) => c.url.startsWith('/api/v1/bills?status=needs_review'))).toBe(true));
    expect(screen.queryByText('No notifications yet')).not.toBeInTheDocument();
  });

  it('shows the brand, an EN / ह toggle and a profile circle that opens /more', async () => {
    sessionStorage.setItem('munshi.token', 'jwt-1');
    renderApp('/books');
    const profile = await screen.findByRole('link', { name: 'Profile' });
    expect(profile).toHaveTextContent('L');
    expect(profile).toHaveAttribute('href', '/more');
    expect(screen.getByRole('button', { name: 'English' })).toHaveTextContent('EN');
    expect(screen.getByRole('button', { name: 'हिन्दी' })).toHaveTextContent('ह');
    expect(screen.getByText('Munshi')).toBeInTheDocument();
    // Under the brand name the header shows the shop name, not the username.
    expect(screen.getByText('Lakshmi Kirana')).toBeInTheDocument();
    expect(screen.queryByText('lakshmi')).not.toBeInTheDocument();
  });

  describe('settings: edit the account', () => {
    const openSettings = async () => {
      sessionStorage.setItem('munshi.token', 'jwt-1');
      renderApp('/more/settings');
      await screen.findByRole('heading', { name: 'Settings' });
    };
    const patchCalls = () => calls.filter((c) => c.url === '/api/v1/auth/me' && c.method === 'PATCH');

    it('shows the current shop name and username in editable fields', async () => {
      await openSettings();
      expect(screen.getByLabelText(/^Shop name/)).toHaveValue('Lakshmi Kirana');
      expect(screen.getByLabelText(/^Username/)).toHaveValue('lakshmi');
      expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled();
    });

    it('saves only the shop name, with no password, and the header shows it at once', async () => {
      await openSettings();
      fireEvent.change(screen.getByLabelText(/^Shop name/), { target: { value: 'Lakshmi Mart' } });
      expect(screen.queryByLabelText(/^Current password/)).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
      expect(await screen.findByText('Saved.')).toBeInTheDocument();
      expect(JSON.parse(patchCalls()[0].body)).toEqual({ shop_name: 'Lakshmi Mart' });
      expect(screen.getByText('Lakshmi Mart', { selector: 'span' })).toBeInTheDocument();
    });

    it('asks for the current password when the username or password changes', async () => {
      await openSettings();
      fireEvent.change(screen.getByLabelText(/^Username/), { target: { value: 'lakshmi2' } });
      const save = screen.getByRole('button', { name: 'Save changes' });
      expect(save).toBeDisabled();
      fireEvent.change(screen.getByLabelText(/^Current password/), { target: { value: 'right' } });
      expect(save).toBeEnabled();
      fireEvent.change(screen.getByLabelText(/^New password/), { target: { value: 'short' } });
      expect(save).toBeDisabled(); // under 8 characters
      fireEvent.change(screen.getByLabelText(/^New password/), { target: { value: 'a-new-password' } });
      expect(save).toBeEnabled();
      fireEvent.click(save);
      await screen.findByText('Saved.');
      expect(JSON.parse(patchCalls()[0].body)).toEqual({
        username: 'lakshmi2',
        password: 'a-new-password',
        current_password: 'right',
      });
      // The password fields are cleared after saving.
      expect(screen.queryByLabelText(/^Current password/)).not.toBeInTheDocument();
    });

    it('explains a taken username and a wrong current password, and stays signed in', async () => {
      await openSettings();
      fireEvent.change(screen.getByLabelText(/^Username/), { target: { value: 'taken' } });
      fireEvent.change(screen.getByLabelText(/^Current password/), { target: { value: 'right' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('already taken');

      fireEvent.change(screen.getByLabelText(/^Username/), { target: { value: 'fresh-name' } });
      expect(screen.queryByRole('alert')).not.toBeInTheDocument(); // editing clears the message
      fireEvent.change(screen.getByLabelText(/^Current password/), { target: { value: 'wrong' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('current password is not right');
      expect(getToken()).toBe('jwt-1');
    });
  });

  it('lists the More menu entries and signs out', async () => {
    sessionStorage.setItem('munshi.token', 'jwt-1');
    renderApp('/more');
    for (const name of ['GSTR-2B', 'Pay calendar', 'Disputes', 'Stock', 'Udhaar', 'Settings']) {
      expect(await screen.findByRole('link', { name: new RegExp(name) })).toBeInTheDocument();
    }
    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));
    expect(await screen.findByRole('heading', { name: 'Sign in to Munshi' })).toBeInTheDocument();
    expect(getToken()).toBeNull();
  });

  it('switches language without a reload and stores it with PATCH /auth/me/language', async () => {
    sessionStorage.setItem('munshi.token', 'jwt-1');
    renderApp('/more/settings');
    expect(await screen.findByRole('heading', { name: 'Settings' })).toBeInTheDocument();

    fireEvent.click(screen.getAllByRole('button', { name: 'हिन्दी' })[0]);
    expect(await screen.findByRole('heading', { name: 'सेटिंग्स' })).toBeInTheDocument();

    await waitFor(() => expect(calls.some((c) => c.url === '/api/v1/auth/me/language')).toBe(true));
    const patch = calls.find((c) => c.url === '/api/v1/auth/me/language');
    expect(patch.method).toBe('PATCH');
    expect(JSON.parse(patch.body)).toEqual({ language: 'hi' });
    expect(patch.headers.Authorization).toBe('Bearer jwt-1');
  });
});
