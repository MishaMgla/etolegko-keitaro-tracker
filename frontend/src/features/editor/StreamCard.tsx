import type { StreamView } from '@/api/types';
import { Card, CardContent } from '@/components/ui/card';

export function StreamCard({ stream }: { stream: StreamView }) {
  return (
    <Card size="sm">
      <CardContent>
        <h2 className="font-medium">{stream.name}</h2>
      </CardContent>
    </Card>
  );
}
