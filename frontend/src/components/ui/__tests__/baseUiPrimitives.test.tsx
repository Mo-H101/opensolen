import fs from 'node:fs';
import path from 'node:path';
import React, { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { CSPProvider } from '@base-ui/react/csp-provider';
import { ChatHeader } from '../../ChatHeader';
import { ReasoningBlock } from '../../ReasoningBlock';
import {
  DialogBackdrop,
  DialogClose,
  DialogPopup,
  DialogPortal,
  DialogRoot,
  DialogTitle,
  DialogTrigger,
} from '../Dialog';
import {
  DrawerBackdrop,
  DrawerClose,
  DrawerPopup,
  DrawerPortal,
  DrawerRoot,
  DrawerTitle,
  DrawerTrigger,
} from '../Drawer';
import {
  PopoverPopup,
  PopoverPortal,
  PopoverPositioner,
  PopoverRoot,
  PopoverTrigger,
} from '../Popover';
import { TabsList, TabsPanel, TabsRoot, TabsTab } from '../Tabs';
import { AppToastProvider, showAppToast } from '../Toast';

function walkSourceFiles(dir: string): string[] {
  const results: string[] = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      results.push(...walkSourceFiles(full));
    } else if (/\.(ts|tsx)$/.test(entry.name)) {
      results.push(full);
    }
  }
  return results;
}

describe('M3.2 Base UI Primitives & Focus-Restoration Guarantees', () => {
  it('traps focus inside Dialog and restores focus to trigger button on Escape', async () => {
    const user = userEvent.setup();
    render(
      <CSPProvider disableStyleElements>
        <DialogRoot>
          <DialogTrigger>Open Settings Dialog</DialogTrigger>
          <DialogPortal>
            <DialogBackdrop />
            <DialogPopup>
              <DialogTitle>Settings Dialog</DialogTitle>
              <button type="button">Inside Action</button>
              <DialogClose>Close</DialogClose>
            </DialogPopup>
          </DialogPortal>
        </DialogRoot>
      </CSPProvider>
    );

    const trigger = screen.getByRole('button', { name: 'Open Settings Dialog' });
    await user.click(trigger);

    const dialog = await screen.findByRole('dialog');
    expect(dialog).toBeInTheDocument();
    await waitFor(() => {
      expect(dialog.contains(document.activeElement)).toBe(true);
    });

    await user.keyboard('{Escape}');
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    await waitFor(() => {
      expect(document.activeElement).toBe(trigger);
    });
  });

  it('traps focus inside Drawer and restores focus to trigger button on Escape', async () => {
    const user = userEvent.setup();
    render(
      <CSPProvider disableStyleElements>
        <DrawerRoot>
          <DrawerTrigger>Open Knowledge Drawer</DrawerTrigger>
          <DrawerPortal>
            <DrawerBackdrop />
            <DrawerPopup>
              <DrawerTitle>Knowledge Vault</DrawerTitle>
              <input aria-label="Filter docs" />
              <DrawerClose>Close Drawer</DrawerClose>
            </DrawerPopup>
          </DrawerPortal>
        </DrawerRoot>
      </CSPProvider>
    );

    const trigger = screen.getByRole('button', { name: 'Open Knowledge Drawer' });
    await user.click(trigger);

    const dialog = await screen.findByRole('dialog');
    expect(dialog).toBeInTheDocument();
    await waitFor(() => {
      expect(dialog.contains(document.activeElement)).toBe(true);
    });

    await user.keyboard('{Escape}');
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    await waitFor(() => {
      expect(document.activeElement).toBe(trigger);
    });
  });

  it('supports layered Escape dismissal: first Escape closes nested Popover, second closes parent Dialog', async () => {
    const user = userEvent.setup();
    render(
      <CSPProvider disableStyleElements>
        <DialogRoot>
          <DialogTrigger>Open Parent Dialog</DialogTrigger>
          <DialogPortal>
            <DialogBackdrop />
            <DialogPopup>
              <DialogTitle>Parent Dialog</DialogTitle>
              <PopoverRoot modal={false}>
                <PopoverTrigger>Open Nested Popover</PopoverTrigger>
                <PopoverPortal>
                  <PopoverPositioner>
                    <PopoverPopup>
                      <div>Nested Popover Content</div>
                    </PopoverPopup>
                  </PopoverPositioner>
                </PopoverPortal>
              </PopoverRoot>
            </DialogPopup>
          </DialogPortal>
        </DialogRoot>
      </CSPProvider>
    );

    await user.click(screen.getByRole('button', { name: 'Open Parent Dialog' }));
    expect(await screen.findByText('Parent Dialog')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Open Nested Popover' }));
    expect(await screen.findByText('Nested Popover Content')).toBeInTheDocument();

    // First Escape: closes ONLY the nested Popover; Parent Dialog stays open
    await user.keyboard('{Escape}');
    await waitFor(() => {
      expect(screen.queryByText('Nested Popover Content')).not.toBeInTheDocument();
    });
    expect(screen.getByText('Parent Dialog')).toBeInTheDocument();

    // Second Escape: closes the Parent Dialog
    await user.keyboard('{Escape}');
    await waitFor(() => {
      expect(screen.queryByText('Parent Dialog')).not.toBeInTheDocument();
    });
  });

  it('filters grouped models in Model Selector Combobox and selects with ArrowDown + Enter', async () => {
    const user = userEvent.setup();
    const onSelectModel = vi.fn();

    render(
      <CSPProvider disableStyleElements>
        <ChatHeader
          isDark={true}
          sidebarOpen={true}
          onOpenSidebar={vi.fn()}
          onOpenMobileDrawer={vi.fn()}
          models={[
            { id: 'auto', owned_by: 'freellmapi' },
            { id: 'gemini/gemini-2.5-pro', owned_by: 'google' },
            { id: 'claude-3.7-sonnet', owned_by: 'anthropic' },
          ]}
          selectedModelId="auto"
          onSelectModel={onSelectModel}
          escalate={false}
          onToggleEscalate={vi.fn()}
          activeConversation={null}
          currentNotebook={null}
          onEditNotebook={vi.fn()}
          onExportChat={vi.fn()}
          onExportNotebook={vi.fn()}
          onOpenCommandPalette={vi.fn()}
          onNewChat={vi.fn()}
        />
      </CSPProvider>
    );

    const trigger = screen.getByRole('button', { name: /Auto Router/i });
    await user.click(trigger);

    const searchInput = screen.getByPlaceholderText(/Search 3 models/i);
    await user.type(searchInput, 'claude');

    expect(screen.getByText('claude-3.7-sonnet')).toBeInTheDocument();
    expect(screen.queryByText('gemini/gemini-2.5-pro')).not.toBeInTheDocument();

    await user.keyboard('{ArrowDown}{Enter}');
    expect(onSelectModel).toHaveBeenCalledWith('claude-3.7-sonnet');
  });

  it('toggles ReasoningBlock Collapsible aria-expanded via keyboard Enter/Space and navigates Tabs with ArrowRight/ArrowLeft', async () => {
    const user = userEvent.setup();

    function Harness() {
      const [tab, setTab] = useState<string>('general');
      return (
        <div>
          <ReasoningBlock reasoning="Step 1: Verify tokens." isDark={true} />
          <TabsRoot value={tab} onValueChange={(v) => setTab(String(v))}>
            <TabsList>
              <TabsTab value="general">General</TabsTab>
              <TabsTab value="models">Models</TabsTab>
              <TabsTab value="security">Security</TabsTab>
            </TabsList>
            <TabsPanel value="general">General Panel</TabsPanel>
            <TabsPanel value="models">Models Panel</TabsPanel>
            <TabsPanel value="security">Security Panel</TabsPanel>
          </TabsRoot>
        </div>
      );
    }

    render(
      <CSPProvider disableStyleElements>
        <Harness />
      </CSPProvider>
    );

    // Collapsible keyboard toggle
    const reasoningBtn = screen.getByRole('button', { name: /Reasoning trace/i });
    expect(reasoningBtn).toHaveAttribute('aria-expanded', 'false');
    reasoningBtn.focus();
    await user.keyboard('{Enter}');
    expect(reasoningBtn).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('Step 1: Verify tokens.')).toBeVisible();
    await user.keyboard(' ');
    expect(reasoningBtn).toHaveAttribute('aria-expanded', 'false');

    // Tabs roving arrow-key navigation
    const generalTab = screen.getByRole('tab', { name: 'General' });
    const modelsTab = screen.getByRole('tab', { name: 'Models' });
    generalTab.focus();
    await user.keyboard('{ArrowRight}');
    expect(document.activeElement).toBe(modelsTab);
    await user.keyboard('{ArrowLeft}');
    expect(document.activeElement).toBe(generalTab);
  });

  it('triggers non-focus-stealing Toast while textarea is focused', async () => {
    const user = userEvent.setup();
    render(
      <CSPProvider disableStyleElements>
        <AppToastProvider>
          <textarea aria-label="Composer input" />
        </AppToastProvider>
      </CSPProvider>
    );

    const textarea = screen.getByRole('textbox', { name: 'Composer input' });
    await user.click(textarea);
    expect(document.activeElement).toBe(textarea);

    showAppToast('Copied to clipboard');

    expect(await screen.findByText('Copied to clipboard')).toBeInTheDocument();
    expect(document.activeElement).toBe(textarea);
  });

  it('enforces zero root @base-ui/react barrel imports across frontend/src', () => {
    const srcRoot = path.resolve(__dirname, '../../..');
    const files = walkSourceFiles(srcRoot);
    const rootBarrelRegex = /from\s+['"]@base-ui\/react['"]/;
    const offenders: string[] = [];

    for (const file of files) {
      // Skip this test file itself
      if (file.endsWith('baseUiPrimitives.test.tsx')) continue;
      const content = fs.readFileSync(file, 'utf8');
      if (rootBarrelRegex.test(content)) {
        offenders.push(path.relative(srcRoot, file));
      }
    }

    expect(offenders).toEqual([]);
  });
});
