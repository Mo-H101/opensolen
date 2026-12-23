import React from 'react';
import { Toast as BaseToast } from '@base-ui/react/toast';

export const opensolenToastManager = BaseToast.createToastManager();

export function useAppToast() {
  return BaseToast.useToastManager();
}

export function showAppToast(message: string, timeout = 2600): string {
  return opensolenToastManager.add({
    description: message,
    timeout,
  });
}

function ToastList() {
  const { toasts } = BaseToast.useToastManager();

  return (
    <>
      {toasts.map((toast) => (
        <BaseToast.Root
          key={toast.id}
          toast={toast}
          className="pointer-events-auto flex items-center gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l3)] px-4 py-2.5 text-xs font-medium text-[var(--text-primary)] shadow-2xl data-[open]:opensolen-fade-in"
        >
          <BaseToast.Content className="min-w-0 flex-1">
            {toast.title && (
              <BaseToast.Title className="font-semibold text-[var(--text-primary)]" />
            )}
            <BaseToast.Description className="text-[var(--text-primary)]" />
          </BaseToast.Content>
        </BaseToast.Root>
      ))}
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
