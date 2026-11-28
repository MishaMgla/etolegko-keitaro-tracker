import { screen, within } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';

import { renderWithProviders } from '@/test/render';

import { GeoMultiSelect, type GeoMultiSelectProps } from './GeoMultiSelect';

type HarnessProps = Partial<Omit<GeoMultiSelectProps, 'value'>> & { initial?: string[] };

/** Как в форме: значение живёт снаружи компонента. */
function Harness({ initial = [], onChange, ...props }: HarnessProps) {
  const [value, setValue] = useState(initial);
  return (
    <GeoMultiSelect
      {...props}
      value={value}
      onChange={(codes) => {
        setValue(codes);
        onChange?.(codes);
      }}
    />
  );
}

function setup(props: HarnessProps = {}) {
  const onChange = vi.fn();
  const view = renderWithProviders(
    <>
      <label htmlFor="geo">Гео</label>
      <Harness id="geo" onChange={onChange} {...props} />
    </>,
  );
  const trigger = screen.getByRole('button', { name: 'Гео' });
  const open = async () => {
    await view.user.click(trigger);
    return screen.getByRole('combobox', { name: 'Поиск страны' });
  };
  return { ...view, onChange, trigger, open };
}

const chips = () => screen.queryByRole('list', { name: 'Выбранные страны' });
const option = (name: RegExp) => screen.getByRole('option', { name });

describe('GeoMultiSelect', () => {
  it.each(['ав', 'АВ', 'au', 'AU', ' Австрал '])('по запросу «%s» находит Австралию', async (query) => {
    const { user, open } = setup();

    await user.type(await open(), query);

    expect(option(/Австралия/)).toBeInTheDocument();
    expect(screen.queryByRole('option', { name: /Германия/ })).not.toBeInTheDocument();
  });

  it('точный код ставит первым', async () => {
    const { user, open } = setup();

    await user.type(await open(), 'au');

    expect(screen.getAllByRole('option')[0]).toHaveAccessibleName(/Австралия/);
  });

  it('названия, начинающиеся с запроса, ставит выше вхождений', async () => {
    const { user, open } = setup();

    await user.type(await open(), 'ав');

    const names = screen.getAllByRole('option').map((item) => item.textContent);
    expect(names.slice(0, 2)).toEqual(['AUАвстралия', 'ATАвстрия']);
    expect(names).toContain('MRМавритания');
  });

  it('не различает «е» и «ё»', async () => {
    const { user, open } = setup();

    await user.type(await open(), 'тёркс');

    expect(option(/Тёркс и Кайкос/)).toBeInTheDocument();
    await user.clear(screen.getByRole('combobox', { name: 'Поиск страны' }));
    await user.type(screen.getByRole('combobox', { name: 'Поиск страны' }), 'теркс');
    expect(option(/Тёркс и Кайкос/)).toBeInTheDocument();
  });

  it('сообщает, что ничего не найдено, и по Enter ничего не выбирает', async () => {
    const { user, open, onChange } = setup();

    await user.type(await open(), 'zzz{Enter}');

    expect(screen.getByRole('status')).toHaveTextContent('Ничего не найдено');
    expect(screen.queryByRole('option')).not.toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
  });

  it('Enter выбирает, список остаётся открытым, а поиск очищается', async () => {
    const { user, open, onChange } = setup();
    const input = await open();

    await user.type(input, 'au{Enter}');

    expect(onChange).toHaveBeenLastCalledWith(['AU']);
    expect(input).toHaveValue('');
    expect(input).toHaveFocus();
    expect(within(chips()!).getByText('Австралия (AU)')).toBeInTheDocument();
    expect(option(/Австралия, выбрана/)).toHaveAttribute('data-checked', 'true');
    expect(screen.getByRole('status')).toHaveTextContent('Выбрано стран: 1');
  });

  it('стрелки двигают подсветку, Enter берёт подсвеченную страну', async () => {
    const { user, open, onChange } = setup();

    await user.type(await open(), 'ав');
    await user.keyboard('{ArrowDown}{Enter}');

    expect(onChange).toHaveBeenLastCalledWith(['AT']);
  });

  it('выбирает мышью несколько стран по порядку и оставляет фокус в поиске', async () => {
    const { user, open, onChange } = setup();
    const input = await open();

    await user.click(option(/Германия/));
    await user.click(option(/Австралия/));

    expect(onChange).toHaveBeenLastCalledWith(['DE', 'AU']);
    expect(input).toHaveFocus();
  });

  it('повторный выбор не дублирует страну', async () => {
    const { user, open, onChange } = setup();
    const input = await open();

    await user.type(input, 'au{Enter}');
    await user.type(input, 'au{Enter}');
    await user.click(option(/Австралия/));

    expect(onChange).toHaveBeenCalledTimes(1);
    expect(within(chips()!).getAllByRole('listitem')).toHaveLength(1);
  });

  it('крестик удаляет страну и переносит фокус на соседнюю', async () => {
    const { user, onChange, trigger } = setup({ initial: ['AU', 'DE', 'FR'] });

    await user.click(screen.getByRole('button', { name: 'Убрать Германия' }));

    expect(onChange).toHaveBeenLastCalledWith(['AU', 'FR']);
    expect(screen.getByRole('button', { name: 'Убрать Франция' })).toHaveFocus();

    await user.keyboard('{Enter}');
    expect(onChange).toHaveBeenLastCalledWith(['AU']);
    expect(screen.getByRole('button', { name: 'Убрать Австралия' })).toHaveFocus();

    await user.keyboard(' ');
    expect(onChange).toHaveBeenLastCalledWith([]);
    expect(trigger).toHaveFocus();
    expect(chips()).not.toBeInTheDocument();
  });

  it('Backspace в пустом поиске удаляет последнюю', async () => {
    const { user, open, onChange } = setup({ initial: ['AU', 'DE'] });
    await open();

    await user.keyboard('{Backspace}');

    expect(onChange).toHaveBeenLastCalledWith(['AU']);
  });

  it('Backspace в непустом поиске стирает только текст', async () => {
    const { user, open, onChange } = setup({ initial: ['AU'] });
    const input = await open();

    await user.type(input, 'de{Backspace}{Backspace}');

    expect(input).toHaveValue('');
    expect(onChange).not.toHaveBeenCalled();
  });

  it('удержанный Backspace не стирает выбранное', async () => {
    const { user, open, onChange } = setup({ initial: ['AU', 'DE'] });
    await open();

    // Вторая и следующие `keydown` при удержании приходят с `repeat`.
    await user.keyboard('{Backspace>3/}');

    expect(onChange).toHaveBeenCalledTimes(1);
  });

  it('открывается с клавиатуры, Escape закрывает, возвращает фокус и сбрасывает поиск', async () => {
    const { user, trigger } = setup();

    await user.tab();
    expect(trigger).toHaveFocus();
    await user.keyboard('{Enter}');
    expect(screen.getByRole('combobox', { name: 'Поиск страны' })).toHaveFocus();
    expect(screen.getByRole('listbox', { name: 'Страны' })).toBeInTheDocument();
    expect(trigger).toHaveAttribute('aria-expanded', 'true');

    await user.keyboard('au{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();

    await user.keyboard(' ');
    expect(screen.getByRole('combobox', { name: 'Поиск страны' })).toHaveValue('');
  });

  it('помечает кнопку при invalid', () => {
    const { trigger } = setup({ invalid: true });

    expect(trigger).toHaveAttribute('aria-invalid', 'true');
  });

  it('без invalid не помечает', () => {
    const { trigger } = setup();

    expect(trigger).not.toHaveAttribute('aria-invalid');
  });
});
