import { Route, Routes } from 'react-router';

import { Layout } from '@/components/Layout';
import { NotFound } from '@/components/NotFound';
import { CampaignsPage } from '@/features/campaigns/CampaignsPage';
import { CreateCampaignPage } from '@/features/creator/CreateCampaignPage';
import { CampaignPage } from '@/features/editor/CampaignPage';
import { SystemPage } from '@/features/system/SystemPage';

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<CampaignsPage />} />
        <Route path="/create" element={<CreateCampaignPage />} />
        <Route path="/campaigns/:id" element={<CampaignPage />} />
        <Route path="/system" element={<SystemPage />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
