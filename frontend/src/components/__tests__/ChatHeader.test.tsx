import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ChatHeader } from '../ChatHeader';

const makeProps = () => ({
  isDark: true,
  sidebarOpen: true,
  onOpenSidebar: vi.fn(),
  onOpenMobileDrawer: vi.fn(),
  models: [
    { id: 'auto', owned_by: 'freellmapi' },
    { id: 'gemini/gemini-2.5-pro', owned_by: 'google' },
  ],
  selectedModelId: 'auto',
  onSelectModel: vi.fn(),
  escalate: false,
  onToggleEscalate: vi.fn(),
  activeConversation: {
    id: 'conv-1',
    title: 'Architecture Review',
    group: 'Today' as const,
    updatedAt: '10:00 AM',
    assistant: 'coding',
    notebookId: null,
    messages: [],
    loaded: true,
  },
  currentNotebook: null,
  onEditNotebook: vi.fn(),
  onExportChat: vi.fn(),
  onExportNotebook: vi.fn(),
  onOpenCommandPalette: vi.fn(),
  onNewChat: vi.fn(),
});

describe('ChatHeader', () => {
  it('supports model selection, Heavy/Escalate toggle, Export menu, and Command Palette trigger', async () => {
    const user = userEvent.setup();
    const props = makeProps();
    render(<ChatHeader {...props} />);

    // Open model selector and pick a manual model
    await user.click(screen.getByRole('button', { name: /Auto Router/i }));
    await user.click(screen.getByText('gemini/gemini-2.5-pro'));
    expect(props.onSelectModel).toHaveBeenCalledWith('gemini/gemini-2.5-pro');

    // Heavy / Deep Reasoning toggle via More menu
    await user.click(screen.getByRole('button', { name: /More chat actions/i }));
    await user.click(await screen.findByText(/Heavy \/ Deep Reasoning/i));
    expect(props.onToggleEscalate).toHaveBeenCalledTimes(1);

    // Command Palette trigger via More menu
    await user.click(screen.getByRole('button', { name: /More chat actions/i }));
    await user.click(await screen.findByText(/Command Palette/i));
    expect(props.onOpenCommandPalette).toHaveBeenCalledTimes(1);

    // Export menu -> MD and PDF
    await user.click(screen.getByRole('button', { name: /Export/i }));
    await user.click(await screen.findByText('Export Chat (.md)'));
    expect(props.onExportChat).toHaveBeenCalledWith('md');

    await user.click(screen.getByRole('button', { name: /Export/i }));
    await user.click(await screen.findByText('Export Chat (.pdf)'));
    expect(props.onExportChat).toHaveBeenCalledWith('pdf');
  });

  it('opens Voice & Speed popover, shows offline neural status, updates voice and speed, and dismisses on Escape', async () => {
    const user = userEvent.setup();
    const onSelectTTSVoice = vi.fn();
    const onSelectTTSRate = vi.fn();
    const onOpenTTSMenu = vi.fn();

    render(
      <ChatHeader
        {...makeProps()}
        ttsVoice="auto"
        ttsRate={1.0}
        ttsProvider="local"
        ttsModelsReady={{ kokoro: true, piper_fa: true }}
        ttsActiveEngine="browser"
        onSelectTTSVoice={onSelectTTSVoice}
        onSelectTTSRate={onSelectTTSRate}
        onOpenTTSMenu={onOpenTTSMenu}
      />
    );

    const trigger = screen.getByRole('button', { name: /Voice & Speed settings/i });
    await user.click(trigger);
    expect(onOpenTTSMenu).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('dialog', { name: /Voice and speed settings/i })).toBeInTheDocument();
    expect(screen.getByText('Offline Neural Ready')).toBeInTheDocument();
    expect(screen.getByText('Used browser fallback')).toBeInTheDocument();
    expect(screen.getByText('Auto (Smart EN/FA)')).toBeInTheDocument();
    expect(screen.getByText('Heart')).toBeInTheDocument();
    expect(screen.getByText('Bella')).toBeInTheDocument();
    expect(screen.getByText('Amir')).toBeInTheDocument();
    expect(screen.getByText('Gyro')).toBeInTheDocument();
    expect(screen.getAllByText('EN · kokoro').length).toBeGreaterThanOrEqual(4);
    expect(screen.getAllByText('FA · piper').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('Browser (Offline)')).toBeInTheDocument();

    await user.click(screen.getByText('Amir'));
    expect(onSelectTTSVoice).toHaveBeenCalledWith('fa_IR-amir-medium');

    await user.click(screen.getByText('Browser (Offline)'));
    expect(onSelectTTSVoice).toHaveBeenCalledWith('browser');

    await user.click(screen.getByRole('button', { name: '1.25x' }));
    expect(onSelectTTSRate).toHaveBeenCalledWith(1.25);

    await user.keyboard('{Escape}');
    expect(
      screen.queryByRole('dialog', { name: /Voice and speed settings/i })
    ).not.toBeInTheDocument();
  });

  it('dismisses Model, Voice, and Export popovers on outside click/Escape, keeps Model open while searching, and switches menus in one click', async () => {
    const user = userEvent.setup();
    render(
      <div>
        <button type="button">Outside Header</button>
        <ChatHeader
          {...makeProps()}
          ttsVoice="auto"
          ttsRate={1.0}
          onSelectTTSVoice={vi.fn()}
          onSelectTTSRate={vi.fn()}
          onOpenTTSMenu={vi.fn()}
        />
      </div>
    );

    const outside = screen.getByRole('button', { name: 'Outside Header' });
    const modelTrigger = screen.getByRole('button', { name: /Auto Router/i });
    const voiceTrigger = screen.getByRole('button', { name: /Voice & Speed settings/i });
    const exportTrigger = screen.getByRole('button', { name: /Export/i });

    // Open Model selector -> clicking & typing inside search input keeps it open
    await user.click(modelTrigger);
    const searchInput = screen.getByPlaceholderText(/Search 2 models/i);
    await user.click(searchInput);
    await user.type(searchInput, 'gemini');
    expect(screen.getByText('gemini/gemini-2.5-pro')).toBeInTheDocument();

    // Clicking Model trigger again cleanly toggles closed (no double-toggle reopen)
    await user.click(modelTrigger);
    expect(screen.queryByPlaceholderText(/Search 2 models/i)).not.toBeInTheDocument();

    // Open Model selector -> clicking outside closes it
    await user.click(modelTrigger);
    expect(screen.getByPlaceholderText(/Search 2 models/i)).toBeInTheDocument();
    await user.click(outside);
    expect(screen.queryByPlaceholderText(/Search 2 models/i)).not.toBeInTheDocument();

    // Open Model selector -> clicking Voice trigger closes Model and opens Voice in 1 click
    await user.click(modelTrigger);
    expect(await screen.findByPlaceholderText(/Search 2 models/i)).toBeInTheDocument();
    await user.click(voiceTrigger);
    expect(screen.queryByPlaceholderText(/Search 2 models/i)).not.toBeInTheDocument();
    expect(
      await screen.findByRole('dialog', { name: /Voice and speed settings/i })
    ).toBeInTheDocument();

    // Clicking Export trigger while Voice is open closes Voice and opens Export in 1 click
    await user.click(exportTrigger);
    expect(
      screen.queryByRole('dialog', { name: /Voice and speed settings/i })
    ).not.toBeInTheDocument();
    expect(await screen.findByText('Export Chat (.md)')).toBeInTheDocument();

    // Clicking outside Export closes it
    await user.click(outside);
    await waitFor(() => {
      expect(screen.queryByText('Export Chat (.md)')).not.toBeInTheDocument();
    });
  });
});
