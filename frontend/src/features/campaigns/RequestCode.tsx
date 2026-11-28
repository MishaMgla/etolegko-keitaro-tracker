import { CopyButton } from '@/components/CopyButton';
import { shortRequestId } from '@/lib/format';

/** «Код: <8 символов>» с кнопкой, копирующей полный `request_id`. */
export function RequestCode({ requestId }: { requestId: string }) {
  return (
    <span className="flex items-center gap-1">
      Код: {shortRequestId(requestId)}
      <CopyButton value={requestId} label="Скопировать код запроса" />
    </span>
  );
}
