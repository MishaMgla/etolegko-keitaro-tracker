import '@testing-library/jest-dom/vitest';

import { cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';

// Vitest запускается без globals, поэтому Testing Library сама не очищает DOM между тестами.
afterEach(() => {
  cleanup();
});
