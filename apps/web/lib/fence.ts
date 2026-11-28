/** Media/control race fence, independent of socket arrival order. Never reuses a grant. */
export class OutputFence {
  private highest = 0;
  private incarnation: string;
  active: string | null = null;
  binding: string | null = null;

  constructor(incarnation: string) { this.incarnation = incarnation; }

  generation(grant: string): number {
    const prefix = `${this.incarnation}:`;
    if (!grant.startsWith(prefix)) return -1;
    const suffix = grant.slice(prefix.length);
    if (!/^[1-9]\d*$/.test(suffix)) return -1;
    const value = Number(suffix);
    return Number.isSafeInteger(value) ? value : -1;
  }

  arm(grant: string): boolean {
    const generation = this.generation(grant);
    if (generation <= this.highest) return false;
    this.highest = generation;
    this.active = grant;
    this.binding = null;
    return true;
  }

  bind(grant: string, binding: string): boolean {
    if (this.active !== grant || this.binding !== null) return false;
    this.binding = binding;
    return true;
  }

  accepts(grant: string, binding: string): boolean {
    return this.active === grant && this.binding === binding;
  }

  revoke(grant: string): void {
    this.highest = Math.max(this.highest, this.generation(grant));
    if (this.active === grant) { this.active = null; this.binding = null; }
  }

  stop(): void { if (this.active) this.revoke(this.active); }
}
