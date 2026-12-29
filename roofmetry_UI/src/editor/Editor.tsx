import { Link } from 'react-router'
import { imageUrl, type ProjectDetail, type ProjectImage } from '../api/projects.ts'
import { Icon } from '../components/Icon.tsx'
import { ImageViewer } from '../viewer/ImageViewer.tsx'
import { useViewer } from '../viewer/useViewer.ts'
import { AboutImage } from './AboutImage.tsx'

export function Editor({ project, image }: { project: ProjectDetail; image: ProjectImage }) {
  const viewer = useViewer(image.width_px, image.height_px)
  return (
    <div className="editor">
      <header className="editor-bar">
        <Link to="/projects" aria-label="Back to the projects" title="Back to the projects">
          <Icon name="back" />
        </Link>
        <h1>{project.name}</h1>
      </header>
      <ImageViewer
        viewer={viewer}
        url={imageUrl(project)}
        brightUrl={imageUrl(project, 'brightened')}
      />
      <aside className="panel" aria-label="Details">
        <h2>Look at the roof</h2>
        <p className="soft">
          Zoom with the mouse wheel or by pinching. Drag to move the image, or hold Space and drag.
        </p>
        {image.page_count > 1 && project.revision === 0 && (
          <p>
            Page {image.page} of {image.page_count}.{' '}
            <Link to={`/projects/${project.id}/page`}>Choose another page</Link>
          </p>
        )}
        <AboutImage image={image} />
      </aside>
    </div>
  )
}
