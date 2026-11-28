import { zodResolver } from '@hookform/resolvers/zod';
import { ChevronDownIcon, Loader2Icon } from 'lucide-react';
import { type ReactNode, useEffect, useRef, useState } from 'react';
import { useForm, useWatch } from 'react-hook-form';
import { Link } from 'react-router';
import { z } from 'zod';

import { type ApiError, isApiError } from '@/api/errors';
import { useCatalog, useCreateCampaign } from '@/api/hooks';
import type { CampaignCreated, CatalogItem, CreateCampaignIn, ErrorField } from '@/api/types';
import { CopyButton } from '@/components/CopyButton';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from '@/components/ui/card';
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
import { shortRequestId } from '@/lib/format';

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

/** Имя поля из `errors[].field` бэкенда → поле формы. */
const FORM_FIELD_BY_API_NAME: Record<string, keyof FormInput> = {
  name: 'name',
  geo: 'geo',
  offer_id: 'offer',
  domain_id: 'domain_id',
  group_id: 'group_id',
  traffic_source_id: 'traffic_source_id',
};

/** Раскладывает ошибки 422 по полям формы (`geo.0` → `geo`); остальные показывает общий блок. */
function splitErrors(error: ApiError) {
  const fields = new Map<keyof FormInput, string[]>();
  const other: ErrorField[] = [];
  for (const item of error.errors) {
    const [root] = item.field.split('.');
    if (error.status !== 422 || !Object.hasOwn(FORM_FIELD_BY_API_NAME, root)) {
      other.push(item);
      continue;
    }
    const field = FORM_FIELD_BY_API_NAME[root];
    const messages = fields.get(field) ?? [];
    if (!messages.includes(item.message)) {
      fields.set(field, [...messages, item.message]);
    }
  }
  return { fields, other };
}

/** Что известно о кампании в Keitaro после неудачного создания (`context` ответа 502). */
function KeitaroOutcome({ context }: { context: ApiError['context'] }) {
  const { campaign_id: campaignId, rolled_back: rolledBack, may_exist: mayExist, step } = context;
  const steps: Record<string, string> = {
    create_campaign: 'создание кампании',
    create_flow_1: 'создание Flow 1',
    create_flow_2: 'создание Flow 2',
    save_local: 'сохранение в базе',
  };
  const stepLabel = typeof step === 'string' ? steps[step] : undefined;
  return (
    <>
      {stepLabel && <p>Этап: {stepLabel}</p>}
      {typeof campaignId === 'number' && <p>ID кампании в Keitaro: {campaignId}</p>}
      {rolledBack === true && <p>Откат выполнен: созданная кампания удалена из Keitaro.</p>}
      {rolledBack === false && (
        <p className="font-medium">
          Внимание: откат не выполнен — кампания могла остаться в Keitaro. Проверьте и удалите её вручную.
        </p>
      )}
      {mayExist === true && (
        <p className="font-medium">
          Кампания могла быть создана в Keitaro, хотя подтверждения нет. Прежде чем повторять, проверьте{' '}
          <Link to="/">список кампаний</Link>.
        </p>
      )}
    </>
  );
}

/** Ошибка создания, которую нельзя целиком показать у полей. */
function CreateError({ error }: { error: Error }) {
  const apiError = isApiError(error) ? error : null;
  const split = apiError && splitErrors(apiError);
  if (split && split.fields.size > 0 && split.other.length === 0) {
    return null;
  }
  return (
    <Alert variant="destructive">
      <AlertTitle>Не удалось создать кампанию</AlertTitle>
      <AlertDescription className="space-y-1 break-words">
        {apiError ? (
          <>
            <p>{apiError.detail}</p>
            {split && split.other.length > 0 && (
              <ul className="list-inside list-disc">
                {split.other.map(({ field, message }) => (
                  <li key={`${field}: ${message}`}>{field ? `${field}: ${message}` : message}</li>
                ))}
              </ul>
            )}
            <KeitaroOutcome context={apiError.context} />
            <div className="flex items-center gap-1">
              <span>Код: {shortRequestId(apiError.requestId)}</span>
              <CopyButton value={apiError.requestId} label="Скопировать код запроса" />
            </div>
          </>
        ) : (
          <p>Непредвиденная ошибка. Проверьте список кампаний, прежде чем повторять.</p>
        )}
      </AlertDescription>
    </Alert>
  );
}

/** Подпись слева, поле справа; уже 640 px — одна колонка. */
const ROW_CLASS = 'sm:grid-cols-[9rem_minmax(0,1fr)] sm:items-start sm:gap-x-4';
const LABEL_CLASS = 'sm:min-h-8';
const CELL_CLASS = 'grid min-w-0 gap-2';

/**
 * `GeoMultiSelect` и `OfferCombobox` не передают `aria-describedby` своей кнопке,
 * поэтому текст ошибки связываем с группой вокруг них.
 */
function DescribedGroup({
  label,
  children,
  fieldRef,
}: {
  label: string;
  children: ReactNode;
  fieldRef: (node: { focus: () => void } | null) => void;
}) {
  const { error, formMessageId } = useFormField();
  return (
    <div
      ref={(node) =>
        fieldRef(
          node
            ? {
                focus: () => node.querySelector<HTMLButtonElement>('button[aria-haspopup="dialog"]')?.focus(),
              }
            : null,
        )
      }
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

/** Результат создания: URL кампании и переход в редактор (CR-6). */
function CreatedCard({ result, onReset }: { result: CampaignCreated; onReset: () => void }) {
  const { campaign, url } = result;
  return (
    <Card>
      <CardHeader>
        <CardTitle role="heading" aria-level={2}>
          Кампания создана
        </CardTitle>
        <p className="break-words text-muted-foreground">{campaign.name}</p>
      </CardHeader>
      <CardContent className="space-y-1">
        <p className="font-medium">URL кампании</p>
        <div className="flex items-center gap-2">
          <code className="min-w-0 flex-1 rounded-md bg-muted px-2 py-1 break-all">{url}</code>
          <CopyButton value={url} label="Скопировать URL" />
        </div>
      </CardContent>
      <CardFooter className="flex-col items-stretch gap-2 sm:flex-row">
        <Button asChild>
          <Link to={`/campaigns/${campaign.id}`}>Открыть в редакторе</Link>
        </Button>
        <Button type="button" variant="outline" onClick={onReset}>
          Создать ещё одну
        </Button>
      </CardFooter>
    </Card>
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
  const formElement = useRef<HTMLFormElement>(null);
  const [focusField, setFocusField] = useState<{ field: keyof FormInput } | null>(null);
  useEffect(() => {
    if (focusField) {
      const labels: Record<keyof FormInput, string> = {
        name: 'Имя',
        geo: 'Гео',
        offer: 'Оффер',
        domain_id: 'Домен',
        group_id: 'Группа',
        traffic_source_id: 'Источник трафика',
      };
      const label = Array.from(formElement.current?.querySelectorAll('label') ?? []).find(
        (item) => item.textContent === labels[focusField.field],
      );
      if (label?.htmlFor) document.getElementById(label.htmlFor)?.focus();
    }
  }, [focusField]);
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
    } catch (error) {
      // Всё, чего нет у полей, покажет `CreateError` по `create.error`.
      if (isApiError(error)) {
        showFieldErrors(error);
      }
    } finally {
      inFlight.current = false;
    }
  }

  function showFieldErrors(error: ApiError) {
    const { fields } = splitErrors(error);
    for (const [field, messages] of fields) {
      form.setError(field, { type: 'server', message: messages.join('; ') });
    }
    const first = (['name', 'geo', 'offer', 'domain_id', 'group_id', 'traffic_source_id'] as const).find(
      (field) => fields.has(field),
    );
    if (first) setFocusField({ field: first });
    if (CATALOG_FIELDS.some(({ name }) => fields.has(name))) {
      setAdvancedOpen(true);
    }
  }

  function startOver() {
    create.reset();
    form.reset();
    setAdvancedOpen(false);
  }

  const heading = <h1 className="text-2xl font-semibold">Создать кампанию</h1>;

  // Форма убрана, чтобы ту же кампанию нельзя было создать ещё раз случайным нажатием.
  if (create.data) {
    return (
      <section className="mx-auto w-full max-w-xl space-y-6">
        {heading}
        <CreatedCard result={create.data} onReset={startOver} />
      </section>
    );
  }

  return (
    <section className="mx-auto w-full max-w-xl space-y-6">
      {heading}
      <Form {...form}>
        <form
          ref={formElement}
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
                  <DescribedGroup label="Гео" fieldRef={field.ref}>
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
                  <DescribedGroup label="Оффер" fieldRef={field.ref}>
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

          {create.error && <CreateError error={create.error} />}

          <Button type="submit" size="lg" className="w-full" disabled={pending}>
            {create.isPending && <Loader2Icon aria-hidden className="animate-spin" />}
            Создать
          </Button>
        </form>
      </Form>
    </section>
  );
}
