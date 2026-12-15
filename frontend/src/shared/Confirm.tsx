import * as Dialog from "@radix-ui/react-dialog";
import { Button } from "./ui";
import { useEffect, useState } from "react";
export function Confirm({
  title,
  pending,
  onConfirm,
}: {
  title: string;
  pending: boolean;
  onConfirm: () => void;
}) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open) return;
    document.documentElement.classList.add("dialog-open");
    return () => document.documentElement.classList.remove("dialog-open");
  }, [open]);
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger asChild>
        <Button type="button" disabled={pending}>
          {title}
        </Button>
      </Dialog.Trigger>
      <Dialog.Portal>
        {open && (
          <div
            className="dialog-overlay"
            aria-hidden="true"
            onPointerDown={() => setOpen(false)}
          />
        )}
        <Dialog.Content className="dialog-content">
          <Dialog.Title>{title}</Dialog.Title>
          <Dialog.Description>
            Confirme a operação na organização atual. O servidor validará
            autorização, versão e regras comerciais.
          </Dialog.Description>
          <div className="actions">
            <Dialog.Close asChild>
              <Button type="button" variant="secondary">
                Voltar
              </Button>
            </Dialog.Close>
            <Dialog.Close asChild>
              <Button type="button" disabled={pending} onClick={onConfirm}>
                Confirmar
              </Button>
            </Dialog.Close>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
