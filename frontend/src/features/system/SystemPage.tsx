import { ErrorLog } from './ErrorLog';
import { StatusCards } from './StatusCards';

export function SystemPage() {
  return (
    <section className="space-y-6">
      <h1 className="text-2xl font-semibold">Система</h1>
      <StatusCards />
      <ErrorLog />
    </section>
  );
}
