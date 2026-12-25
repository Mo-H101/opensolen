import React from 'react';
import { Toast as BaseToast } from '@base-ui/react/toast';

export const opensolenToastManager = BaseToast.createToastManager();

export interface AppToastAction {
  label: string;
  onClick: () => void;
}

export interface AppToastOptions {
  timeout?: number;
  action?: AppToastAction;
}

export function useAppToast() {
  return BaseToast.useToastManager();
}

export function showAppToast(
  message: string,
  timeoutOrOptions: number | AppToastOptions = 2600
): string {
  const timeout =
    typeof timeoutOrOptions === 'number'
      ? timeoutOrOptions
      : (timeoutOrOptions.timeout ?? 2600);
  const action =
    typeof timeoutOrOptions === 'object' && timeoutOrOptions !== null
      ? timeoutOrOptions.action
      : undefined;

  return opensolenToastManager.add({
    description: message,
    timeout,
    data: action ? { action } : undefined,
  });
}

function ToastList() {
  const { toasts, close } = BaseToast.useToastManager();

  return (
    <>
      {toasts.map((toast) => {
        const toastData = toast.data as { action?: AppToastAction } | undefined;
        const action = toastData?.action;
        return (
          <BaseToast.Root
            key={toast.id}
            toast={toast}
            className="pointer-events-auto flex items-center gap-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l3)] px-4 py-2.5 text-xs font-medium text-[var(--text-primary)] shadow-2xl data-[open]:opensolen-fade-in"
          >
            <BaseToast.Content className="min-w-0 flex-1">
              {toast.title && (
                <BaseToast.Title className="font-semibold text-[var(--text-primary)]" />
              )}
              <BaseToast.Description className="text-[var(--text-primary)]" />
            </BaseToast.Content>
            {action && (
              <button
                type="button"
                data-testid="toast-action-btn"
                onClick={() => {
                  action.onClick();
                  close(toast.id);
                }}
                className="shrink-0 px-2.5 py-1 rounded-lg text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--focus-ring)]"
              >
                {action.label}
              </button>
            )}
          </BaseToast.Root>
        );
      })}
    </>
  );
}

export const AppToastProvider: React.FC<{ children: React.ReactNode }> = ({
  children,
}) => (
  <BaseToast.Provider toastManager={opensolenToastManager} timeout={2600}>
    {children}
    <BaseToast.Portal>
      <BaseToast.Viewport
        aria-label="Notifications"
        className="pointer-events-none fixed bottom-6 end-6 z-[60] flex max-w-sm flex-col gap-2 outline-none"
      >
        <ToastList />
      </BaseToast.Viewport>
    </BaseToast.Portal>
  </BaseToast.Provider>
);
