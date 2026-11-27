import { Link } from 'react-router';

export function NotFound() {
  return (
    <section className="space-y-2">
      <h1 className="text-2xl font-semibold">Страница не найдена</h1>
      <p>
        <Link to="/" className="underline underline-offset-4">
          К списку кампаний
        </Link>
      </p>
    </section>
  );
}
