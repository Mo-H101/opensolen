import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Composer } from '../Composer';
import { DEFAULT_ASSISTANTS } from '../../types/chat';

const makeProps = () => ({
  isDark: true,
  input: '',
  onInputChange: vi.fn(),
  textareaRef: React.createRef<HTMLTextAreaElement>(),
  isGenerating: false,
  uploadingKnowledge: false,
  agentMode: false,
  onToggleAgentMode: vi.fn(),
  deepThink: false,
  onToggleDeepThink: vi.fn(),
  escalate: false,
  onToggleEscalate: vi.fn(),
  searchAllDocs: false,
  onToggleSearchAllDocs: vi.fn(),
  attachedSourceIds: [],
  knowledgeSources: [],
  currentNotebook: null,
  currentNotebookSources: [],
  ttlDays: 7,
  assistants: DEFAULT_ASSISTANTS,
  selectedAssistant: 'auto',
  onSelectAssistant: vi.fn(),
  onToggleAttachSource: vi.fn(),
  onUploadKnowledgeFiles: vi.fn(),
  onRefreshKnowledgeSources: vi.fn(),
  onOpenKnowledgeDrawer: vi.fn(),
  onSend: vi.fn(),
  onStop: vi.fn(),
});

describe('Composer', () => {
  it('disables Send when input is empty and enables Send when non-empty', async () => {
    const user = userEvent.setup();
    const props = makeProps();
    const { rerender } = render(<Composer {...props} input="   " />);
    const sendBtn = screen.getByRole('button', { name: 'Send message' });
    expect(sendBtn).toBeDisabled();

    rerender(<Composer {...props} input="Hello OpenSolen" />);
    const enabledSend = screen.getByRole('button', { name: 'Send message' });
    expect(enabledSend).not.toBeDisabled();
    await user.click(enabledSend);
    expect(props.onSend).toHaveBeenCalledTimes(1);
  });

  it('shows Stop button while generating and toggles Agent Mode via + menu', async () => {
    const user = userEvent.setup();
    const props = makeProps();
    render(<Composer {...props} isGenerating={true} />);

    await user.click(screen.getByRole('button', { name: 'Stop generating' }));
    expect(props.onStop).toHaveBeenCalledTimes(1);

    // Open '+' menu and toggle Agent Mode
    await user.click(screen.getByRole('button', { name: 'Open composer options' }));
    await user.click(screen.getByText('Agent Mode'));
    expect(props.onToggleAgentMode).toHaveBeenCalledTimes(1);
  });

  it('closes + and Mode menus on outside click, Escape, trigger re-click, and switches menus in one click', async () => {
    const user = userEvent.setup();
    const props = makeProps();
    render(
      <div>
        <button type="button">Outside Area</button>
        <Composer {...props} />
      </div>
    );

    const plusBtn = screen.getByRole('button', { name: 'Open composer options' });
    const modeBtn = screen.getByTitle(/Mode: Auto adapts per turn/i);
    const outsideBtn = screen.getByRole('button', { name: 'Outside Area' });

    // 1. Open '+' menu -> click outside closes it
    await user.click(plusBtn);
    expect(screen.getByText('Agent Mode')).toBeInTheDocument();
    await user.click(outsideBtn);
    expect(screen.queryByText('Agent Mode')).not.toBeInTheDocument();

    // 2. Open '+' menu -> press Escape closes it
    await user.click(plusBtn);
    expect(screen.getByText('Agent Mode')).toBeInTheDocument();
    await user.keyboard('{Escape}');
    expect(screen.queryByText('Agent Mode')).not.toBeInTheDocument();

    // 3. Open '+' menu -> clicking '+' trigger again cleanly toggles closed (no double-toggle reopen)
    await user.click(plusBtn);
    expect(screen.getByText('Agent Mode')).toBeInTheDocument();
    await user.click(plusBtn);
    expect(screen.queryByText('Agent Mode')).not.toBeInTheDocument();

    // 4. Open '+' menu -> clicking Mode trigger closes '+' and opens Mode in one click
    await user.click(plusBtn);
    expect(await screen.findByText('Agent Mode')).toBeInTheDocument();
    await user.click(modeBtn);
    expect(screen.queryByText('Agent Mode')).not.toBeInTheDocument();
    expect(await screen.findByText('Coding')).toBeInTheDocument();

    // 5. Clicking outside Mode menu closes it
    await user.click(outsideBtn);
    await waitFor(() => {
      expect(screen.queryByText('Coding')).not.toBeInTheDocument();
    });
  });
});
