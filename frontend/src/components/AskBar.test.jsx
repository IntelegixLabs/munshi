import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { I18nProvider } from '../i18n/index.jsx';
import AskBar from './AskBar.jsx';

const apiMock = vi.hoisted(() => vi.fn());
vi.mock('../api/client.js', () => ({ api: apiMock }));

const renderBar = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}>
      <I18nProvider>
        <AskBar />
      </I18nProvider>
    </QueryClientProvider>,
  );

// The search bar on the page is a real text input; focusing it opens the chat sheet.
const getTrigger = () => screen.getByRole('textbox', { name: 'Ask anything about your shop' });

describe('AskBar chat overlay', () => {
  beforeEach(() => {
    apiMock.mockReset();
  });

  it('opens a bottom sheet with the Ask Munshi heading and a close button', () => {
    renderBar();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    fireEvent.focus(getTrigger());
    const dialog = screen.getByRole('dialog', { name: 'Ask Munshi' });
    expect(dialog).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Ask Munshi' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Close' })).toBeInTheDocument();
  });

  it('shows the send button only when there is text', () => {
    renderBar();
    fireEvent.focus(getTrigger());
    const send = document.querySelector('button[type="submit"]');
    expect(send).toHaveAttribute('aria-hidden', 'true');
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'who do I owe?' } });
    expect(send).toHaveAttribute('aria-hidden', 'false');
    fireEvent.change(screen.getByRole('textbox'), { target: { value: '   ' } });
    expect(send).toHaveAttribute('aria-hidden', 'true');
  });

  it('adds the question and the answer to the chat', async () => {
    apiMock.mockResolvedValue({ answer: 'You owe Rs 500 to Sharma Traders.' });
    renderBar();
    fireEvent.focus(getTrigger());
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'who do I owe?' } });
    fireEvent.click(document.querySelector('button[type="submit"]'));
    expect(screen.getByText('who do I owe?')).toBeInTheDocument();
    expect(await screen.findByText('You owe Rs 500 to Sharma Traders.')).toBeInTheDocument();
    expect(apiMock).toHaveBeenCalledWith('/ask', { method: 'POST', body: { question: 'who do I owe?', lang: 'en' } });
    expect(screen.getByRole('textbox')).toHaveValue('');
  });

  it('shows an error bubble when the answer fails', async () => {
    apiMock.mockRejectedValue(new Error('boom'));
    renderBar();
    fireEvent.focus(getTrigger());
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'hello' } });
    fireEvent.click(document.querySelector('button[type="submit"]'));
    expect(await screen.findByRole('alert')).toHaveTextContent('I could not get an answer');
  });

  it('closes with the close button after the exit animation and keeps the conversation', async () => {
    apiMock.mockResolvedValue({ answer: 'Nothing is due.' });
    renderBar();
    const trigger = getTrigger();
    fireEvent.focus(trigger);
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'anything due?' } });
    fireEvent.click(document.querySelector('button[type="submit"]'));
    await screen.findByText('Nothing is due.');
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    fireEvent.focus(trigger);
    expect(screen.getByText('Nothing is due.')).toBeInTheDocument();
  });

  it('shows a real input with a search icon, and hands focus to the chat input when it opens', () => {
    renderBar();
    const trigger = getTrigger();
    expect(trigger.tagName).toBe('INPUT');
    expect(trigger).not.toHaveAttribute('readonly');
    trigger.focus();
    fireEvent.focus(trigger);
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByRole('textbox')).toHaveFocus();
  });

  it('shows the five starter questions in an empty chat and asks one when tapped', async () => {
    apiMock.mockResolvedValue({ answer: 'Two bills are overdue.' });
    renderBar();
    fireEvent.focus(getTrigger());
    const chips = screen.getAllByRole('listitem');
    expect(chips.map((chip) => chip.textContent)).toEqual([
      'Kisko paise dene hain?',
      'Which bills are overdue?',
      'What is my GST credit at risk?',
      'How much stock do I have?',
      'Kiske pas kitne udhaar hai?',
    ]);
    expect(screen.getByRole('list', { name: 'Suggested questions' })).toHaveClass('flex-wrap');
    fireEvent.click(screen.getByRole('button', { name: 'Which bills are overdue?' }));
    expect(await screen.findByText('Two bills are overdue.')).toBeInTheDocument();
    expect(apiMock).toHaveBeenCalledWith('/ask', { method: 'POST', body: { question: 'Which bills are overdue?', lang: 'en' } });
    // Once the chat has messages, the starters are gone.
    expect(screen.queryByRole('list', { name: 'Suggested questions' })).not.toBeInTheDocument();
  });

  it('clears the chat with the New chat button and shows the starter questions again', async () => {
    apiMock.mockResolvedValue({ answer: 'Two bills are overdue.' });
    renderBar();
    fireEvent.focus(getTrigger());
    const newChat = screen.getByRole('button', { name: 'New chat' });
    // Nothing to clear yet.
    expect(newChat).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Which bills are overdue?' }));
    await screen.findByText('Two bills are overdue.');
    expect(newChat).toBeEnabled();
    fireEvent.click(newChat);
    expect(screen.queryByText('Two bills are overdue.')).not.toBeInTheDocument();
    expect(screen.queryByText('Which bills are overdue?', { selector: 'p' })).not.toBeInTheDocument();
    expect(screen.getByRole('list', { name: 'Suggested questions' })).toBeInTheDocument();
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(newChat).toBeDisabled();
  });

  it('drops a reply that arrives after New chat was pressed', async () => {
    let resolveAnswer;
    apiMock.mockReturnValue(new Promise((resolve) => (resolveAnswer = resolve)));
    renderBar();
    fireEvent.focus(getTrigger());
    fireEvent.click(screen.getByRole('button', { name: 'How much stock do I have?' }));
    expect(screen.getByRole('status')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'New chat' }));
    resolveAnswer({ answer: 'Late answer.' });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.queryByText('Late answer.')).not.toBeInTheDocument();
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('carries text typed into the page input over to the chat input', () => {
    renderBar();
    fireEvent.change(getTrigger(), { target: { value: 'w' } });
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByRole('textbox')).toHaveValue('w');
  });
});
