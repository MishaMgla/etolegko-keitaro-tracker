import { ChevronsUpDownIcon, XIcon } from 'lucide-react';
import { type KeyboardEvent, useRef, useState } from 'react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Command, CommandInput, CommandItem, CommandList } from '@/components/ui/command';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { COUNTRIES, type Country, countryName } from '@/lib/countries';

/** Регистр и «ё» при поиске не различаются. */
function normalize(text: string): string {
  return text.trim().toLocaleLowerCase('ru-RU').replaceAll('ё', 'е');
}

const SEARCH_INDEX = [...COUNTRIES]
  .sort((a, b) => a.name.localeCompare(b.name, 'ru'))
  .map((country) => ({ country, name: normalize(country.name), code: normalize(country.code) }));

/**
 * Страны по части названия или началу кода. Сначала точный код, затем начало названия,
 * начало кода и вхождение в название; внутри группы — по алфавиту.
 */
function searchCountries(search: string): Country[] {
  const query = normalize(search);
  if (!query) {
    return SEARCH_INDEX.map(({ country }) => country);
  }
  const groups: Country[][] = [[], [], [], []];
  for (const { country, name, code } of SEARCH_INDEX) {
    if (code === query) {
      groups[0].push(country);
    } else if (name.startsWith(query)) {
      groups[1].push(country);
    } else if (code.startsWith(query)) {
      groups[2].push(country);
    } else if (name.includes(query)) {
      groups[3].push(country);
    }
  }
  return groups.flat();
}

export interface GeoMultiSelectProps {
  /** Коды ISO 3166-1 alpha-2 в порядке выбора. */
  value: string[];
  onChange: (codes: string[]) => void;
  invalid?: boolean;
  /** `id` кнопки, открывающей список, — для `<label htmlFor>`. */
  id?: string;
}

export function GeoMultiSelect({ value, onChange, invalid = false, id }: GeoMultiSelectProps) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState('');
  const triggerRef = useRef<HTMLButtonElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const removeButtons = useRef(new Map<string, HTMLButtonElement>());
  const matches = searchCountries(search);

  function handleOpenChange(next: boolean) {
    setOpen(next);
    if (!next) {
      setSearch('');
    }
  }

  function select(code: string) {
    if (!value.includes(code)) {
      onChange([...value, code]);
    }
    setSearch('');
    // Щелчок мышью уводит фокус на список: возвращаем его, чтобы можно было печатать дальше.
    inputRef.current?.focus();
  }

  function remove(code: string) {
    const index = value.indexOf(code);
    const rest = value.filter((item) => item !== code);
    // Нажатая кнопка исчезнет: переносим фокус на соседнюю, чтобы он не пропал.
    const neighbour = rest[Math.min(index, rest.length - 1)];
    const target = neighbour ? removeButtons.current.get(neighbour) : triggerRef.current;
    target?.focus();
    onChange(rest);
  }

  function handleSearchKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    // `repeat`: удержание Backspace при очистке поиска не должно стирать выбранное.
    if (event.key === 'Backspace' && search === '' && !event.repeat && value.length > 0) {
      event.preventDefault();
      onChange(value.slice(0, -1));
    }
  }

  return (
    <div className="flex min-w-0 flex-col gap-2">
      {value.length > 0 && (
        <ul aria-label="Выбранные страны" className="flex flex-wrap gap-1.5">
          {value.map((code) => (
            <li key={code} className="flex max-w-full">
              <Badge variant="secondary" className="h-6 max-w-full pr-0.5">
                <span className="truncate">
                  {countryName(code)} ({code})
                </span>
                <button
                  type="button"
                  ref={(node) => {
                    if (!node) {
                      return;
                    }
                    removeButtons.current.set(code, node);
                    return () => {
                      removeButtons.current.delete(code);
                    };
                  }}
                  className="inline-flex size-5 shrink-0 items-center justify-center rounded-full outline-none hover:bg-foreground/10 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
                  aria-label={`Убрать ${countryName(code)}`}
                  onClick={() => remove(code)}
                >
                  <XIcon aria-hidden className="size-3" />
                </button>
              </Badge>
            </li>
          ))}
        </ul>
      )}

      <Popover open={open} onOpenChange={handleOpenChange}>
        <PopoverTrigger asChild>
          <Button
            ref={triggerRef}
            id={id}
            type="button"
            variant="outline"
            className="w-full justify-between font-normal"
            aria-invalid={invalid || undefined}
          >
            <span className="truncate text-muted-foreground">
              {value.length > 0 ? 'Добавить страну' : 'Выберите страны'}
            </span>
            <ChevronsUpDownIcon aria-hidden className="opacity-50" />
          </Button>
        </PopoverTrigger>
        <PopoverContent
          align="start"
          collisionPadding={8}
          aria-label="Выбор стран"
          className="max-h-(--radix-popover-content-available-height) w-(--radix-popover-trigger-width) max-w-[calc(100vw-1rem)] min-w-[min(18rem,calc(100vw-1rem))] p-0"
        >
          <Command shouldFilter={false} label="Поиск страны" className="min-h-0">
            <CommandInput
              ref={inputRef}
              value={search}
              onValueChange={setSearch}
              onKeyDown={handleSearchKeyDown}
              placeholder="Название или код страны"
            />
            <p
              role="status"
              className={matches.length > 0 ? 'sr-only' : 'py-6 text-center text-sm text-muted-foreground'}
            >
              {matches.length > 0 ? `Выбрано стран: ${value.length}` : 'Ничего не найдено'}
            </p>
            <CommandList label="Страны" className="min-h-0 flex-initial">
              {matches.map(({ code, name }) => {
                const selected = value.includes(code);
                return (
                  <CommandItem key={code} value={code} data-checked={selected} onSelect={() => select(code)}>
                    <span className="w-7 shrink-0 text-xs text-muted-foreground">{code}</span>
                    <span className="min-w-0 break-words">{name}</span>
                    {/* `aria-selected` у cmdk означает подсветку, поэтому выбор называем текстом. */}
                    {selected && <span className="sr-only">, выбрана</span>}
                  </CommandItem>
                );
              })}
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>
    </div>
  );
}
