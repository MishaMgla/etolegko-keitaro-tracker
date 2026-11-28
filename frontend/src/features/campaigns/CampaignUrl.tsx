import { CopyButton } from '@/components/CopyButton';

/** URL кампании с копированием. Не ссылка: переход по нему засчитался бы трекером как клик. */
export function CampaignUrl({ url }: { url: string | null }) {
  if (!url) {
    return <span className="text-muted-foreground">URL недоступен</span>;
  }
  return (
    <span className="flex min-w-0 items-center gap-1">
      <span className="min-w-0 break-all">{url}</span>
      <CopyButton value={url} label="Скопировать URL кампании" />
    </span>
  );
}
