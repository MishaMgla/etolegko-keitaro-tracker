import { render, screen } from '@testing-library/react';
import { createElement } from 'react';
import { describe, expect, it } from 'vitest';

function Empty() {
  return createElement('div', { 'data-testid': 'empty' });
}

describe('smoke', () => {
  it('выполняет проверки', () => {
    expect(1 + 1).toBe(2);
  });

  it('рендерит пустой компонент', () => {
    render(createElement(Empty));

    expect(screen.getByTestId('empty')).toBeInTheDocument();
    expect(screen.getByTestId('empty')).toBeEmptyDOMElement();
  });
});
