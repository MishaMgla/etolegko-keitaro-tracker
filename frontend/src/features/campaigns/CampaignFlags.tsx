import { Badge } from '@/components/ui/badge';
import type { CampaignListItem } from '@/api/types';

type Flags = Pick<CampaignListItem, 'created_via_wrapper' | 'synced' | 'deleted_in_keitaro'>;

/** Флаги кампании текстовыми бейджами (ED-1): общие для списка и карточки. */
export function CampaignFlags({ campaign }: { campaign: Flags }) {
  return (
    <span className="flex flex-wrap gap-1">
      {campaign.created_via_wrapper && <Badge variant="secondary">Создана в обёртке</Badge>}
      {campaign.synced && <Badge variant="outline">Синхронизирована</Badge>}
      {campaign.deleted_in_keitaro && <Badge variant="destructive">Удалена в Keitaro</Badge>}
    </span>
  );
}
