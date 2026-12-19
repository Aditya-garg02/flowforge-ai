import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { LabWorkloadForm } from './lab'

afterEach(cleanup)

describe('lab workload controls', () => {
  it('requires an exact high-load confirmation and submits the selected topology', () => {
    const run = vi.fn()
    render(<LabWorkloadForm maxTasks={1000} busy={false} onRun={run} />)
    fireEvent.change(screen.getByLabelText('Queued tasks'), { target: { value: '1000' } })
    fireEvent.change(screen.getByLabelText('Execution order'), { target: { value: 'sequential' } })
    const button = screen.getByRole<HTMLButtonElement>('button', { name: 'Start experiment' })
    expect(button.disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Type RUN 1000 to confirm'), { target: { value: 'run 1000' } })
    expect(button.disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Type RUN 1000 to confirm'), { target: { value: 'RUN 1000' } })
    expect(button.disabled).toBe(false)
    fireEvent.click(button)
    expect(run).toHaveBeenCalledWith(expect.objectContaining({ tasks: 1000, topology: 'sequential', confirmation: 'RUN 1000' }))
  })

  it('disables the 10,000-task option below capacity and blocks a concurrent start', () => {
    render(<LabWorkloadForm maxTasks={1000} busy onRun={vi.fn()} />)
    const values = screen.getAllByRole<HTMLOptionElement>('option')
    expect(values.find((option) => option.value === '10000')?.disabled).toBe(true)
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Start experiment' }).disabled).toBe(true)
  })
})
