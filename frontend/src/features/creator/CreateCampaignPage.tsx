import { zodResolver } from '@hookform/resolvers/zod';
import { ChevronDownIcon, Loader2Icon } from 'lucide-react';
import { type ReactNode, useRef, useState } from 'react';
import { useForm, useWatch } from 'react-hook-form';
import { z } from 'zod';

import { useCatalog, useCreateCampaign } from '@/api/hooks';
import type { CatalogItem, CreateCampaignIn } from '@/api/types';
import { Button } from '@/components/ui/button';
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible';
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
  useFormField,
} from '@/components/ui/form';
import { Input } from '@/components/ui/input';

import { GeoMultiSelect } from './GeoMultiSelect';
import { OfferCombobox } from './OfferCombobox';

/** `null` — пользователь не выбирал: действует значение по умолчанию. */
const catalogId = z.number().int().nullable();

const formSchema = z.object({
  name: z.string().trim().min(1, 'Введите имя кампании'),
  geo: z.array(z.string()).min(1, 'Выберите хотя бы одну страну'),
  offer: catalogId.refine((id): id is number => id !== null, 'Выберите оффер'),
  domain_id: catalogId,
  group_id: catalogId,
  traffic_source_id: catalogId,
});

type FormInput = z.input<typeof formSchema>;
type FormOutput = z.output<typeof formSchema>;

const EMPTY_FORM: FormInput = {
  name: '',
  geo: [],
  offer: null,
  domain_id: null,
  group_id: null,
  traffic_source_id: null,
};

const CATALOG_FIELDS = [
  { name: 'domain_id', label: 'Домен', list: 'domains' },
  { name: 'group_id', label: 'Группа', list: 'groups' },
  { name: 'traffic_source_id', label: 'Источник трафика', list: 'traffic_sources' },
] as const;

type CatalogFieldName = (typeof CATALOG_FIELDS)[number]['name'];

/** Подпись слева, поле справа; уже 640 px — одна колонка. */
const ROW_CLASS = 'sm:grid-cols-[9rem_minmax(0,1fr)] sm:items-start sm:gap-x-4';
const LABEL_CLASS = 'sm:min-h-8';
const CELL_CLASS = 'grid min-w-0 gap-2';

/**
 * `GeoMultiSelect` и `OfferCombobox` не передают `aria-describedby` своей кнопке,
 * поэтому текст ошибки связываем с группой вокруг них.
 */
function DescribedGroup({ label, children }: { label: string; children: ReactNode }) {
  const { error, formMessageId } = useFormField();
  return (
    <div
      role="group"
      aria-label={label}
      aria-describedby={error ? formMessageId : undefined}
      className="min-w-0"
    >
      {children}
    </div>
  );
}

interface CatalogSelectProps extends Omit<React.ComponentProps<'select'>, 'value' | 'onChange'> {
  items: CatalogItem[];
  value: number | null;
  onChange: (id: number | null) => void;
  placeholder: string;
  /** Пустой пункт нужен, только пока нет значения по умолчанию. */
  allowEmpty: boolean;
}

function CatalogSelect({ items, value, onChange, placeholder, allowEmpty, ...props }: CatalogSelectProps) {
  // Показываем то, что уйдёт в запросе, даже если такого ID нет в списке.
  const unlisted = value !== null && !items.some((item) => item.id === value);
  return (
    <select
      {...props}
      className="h-8 w-full min-w-0 rounded-lg border border-input bg-background px-2 text-base outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 md:text-sm"
      value={value ?? ''}
      onChange={(event) => onChange(event.target.value === '' ? null : Number(event.target.value))}
    >
      {allowEmpty && <option value="">{placeholder}</option>}
      {unlisted && <option value={value}>ID {value}</option>}
      {items.map((item) => (
        <option key={item.id} value={item.id}>
          {item.name}
        </option>
      ))}
    </select>
  );
}

export function CreateCampaignPage() {
  const form = useForm<FormInput, unknown, FormOutput>({
    resolver: zodResolver(formSchema),
    defaultValues: EMPTY_FORM,
  });
  const catalog = useCatalog();
  const create = useCreateCampaign();
  const [advancedOpen, setAdvancedOpen] = useState(false);
  // Кнопка блокируется только после перерисовки, а повтор не должен уйти и до неё.
  const inFlight = useRef(false);

  const defaults = catalog.data?.defaults;
  const chosen = useWatch({ control: form.control, name: ['domain_id', 'group_id', 'traffic_source_id'] });
  const missingDefaults =
    defaults !== undefined &&
    CATALOG_FIELDS.some(({ name }, index) => defaults[name] == null && chosen[index] === null);
  const pending = create.isPending || form.formState.isSubmitting;

  async function submit({ name, geo, offer, ...ids }: FormOutput) {
    if (inFlight.current) {
      return;
    }
    inFlight.current = true;
    const effective = (field: CatalogFieldName) => ids[field] ?? defaults?.[field] ?? undefined;
    const body: CreateCampaignIn = {
      name,
      geo,
      offer_id: offer,
      domain_id: effective('domain_id'),
      group_id: effective('group_id'),
      traffic_source_id: effective('traffic_source_id'),
    };
    try {
      await create.mutateAsync(body);
    } finally {
      inFlight.current = false;
    }
  }

  return (
    <section className="mx-auto w-full max-w-xl space-y-6">
      <h1 className="text-2xl font-semibold">Создать кампанию</h1>
      <Form {...form}>
        <form
          noValidate
          aria-label="Новая кампания"
          className="space-y-5"
          onSubmit={(event) => void form.handleSubmit(submit)(event)}
        >
          <FormField
            control={form.control}
            name="name"
            render={({ field }) => (
              <FormItem className={ROW_CLASS}>
                <FormLabel className={LABEL_CLASS}>Имя</FormLabel>
                <div className={CELL_CLASS}>
                  <FormControl>
                    <Input {...field} placeholder="Имя кампании" autoComplete="off" />
                  </FormControl>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />
          <FormField
            control={form.control}
            name="geo"
            render={({ field, fieldState }) => (
              <FormItem className={ROW_CLASS}>
                <FormLabel className={LABEL_CLASS}>Гео</FormLabel>
                <div className={CELL_CLASS}>
                  <DescribedGroup label="Гео">
                    <FormControl>
                      <GeoMultiSelect
                        value={field.value}
                        onChange={field.onChange}
                        invalid={fieldState.invalid}
                      />
                    </FormControl>
                  </DescribedGroup>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />
          <FormField
            control={form.control}
            name="offer"
            render={({ field, fieldState }) => (
              <FormItem className={ROW_CLASS}>
                <FormLabel className={LABEL_CLASS}>Оффер</FormLabel>
                <div className={CELL_CLASS}>
                  <DescribedGroup label="Оффер">
                    <FormControl>
                      <OfferCombobox
                        value={field.value}
                        onChange={(offer) => field.onChange(offer?.id ?? null)}
                        invalid={fieldState.invalid}
                      />
                    </FormControl>
                  </DescribedGroup>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          <Collapsible open={advancedOpen} onOpenChange={setAdvancedOpen} className="space-y-3">
            <CollapsibleTrigger asChild>
              <Button type="button" variant="ghost" className="group">
                Дополнительно
                <ChevronDownIcon
                  aria-hidden
                  className="transition-transform group-data-[state=open]:rotate-180"
                />
              </Button>
            </CollapsibleTrigger>
            {missingDefaults && (
              <p className="text-sm text-muted-foreground">
                Не для всех полей есть значение по умолчанию — выберите его в блоке «Дополнительно».
              </p>
            )}
            {catalog.isError && !catalog.data && (
              <div className="flex flex-col items-start gap-2 text-sm">
                <p className="break-words text-destructive">
                  Не удалось загрузить домены, группы и источники. {catalog.error.message}
                </p>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={catalog.isFetching}
                  onClick={() => void catalog.refetch()}
                >
                  Повторить загрузку
                </Button>
              </div>
            )}
            <CollapsibleContent className="space-y-5">
              {CATALOG_FIELDS.map(({ name, label, list }) => {
                const fallback = defaults?.[name] ?? null;
                return (
                  <FormField
                    key={name}
                    control={form.control}
                    name={name}
                    render={({ field }) => (
                      <FormItem className={ROW_CLASS}>
                        <FormLabel className={LABEL_CLASS}>{label}</FormLabel>
                        <div className={CELL_CLASS}>
                          <FormControl>
                            <CatalogSelect
                              ref={field.ref}
                              name={field.name}
                              onBlur={field.onBlur}
                              items={catalog.data?.[list] ?? []}
                              value={field.value ?? fallback}
                              onChange={field.onChange}
                              placeholder={catalog.isPending ? 'Загрузка…' : 'Не выбрано'}
                              allowEmpty={fallback === null}
                            />
                          </FormControl>
                          {defaults && fallback === null && (
                            <FormDescription>Значение по умолчанию не задано.</FormDescription>
                          )}
                          <FormMessage />
                        </div>
                      </FormItem>
                    )}
                  />
                );
              })}
            </CollapsibleContent>
          </Collapsible>

          <Button type="submit" size="lg" className="w-full" disabled={pending}>
            {create.isPending && <Loader2Icon aria-hidden className="animate-spin" />}
            Создать
          </Button>
        </form>
      </Form>
    </section>
  );
}
