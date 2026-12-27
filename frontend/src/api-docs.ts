// Served from here and not from a CDN: the content security policy allows only this origin.
import 'swagger-ui-dist/swagger-ui.css'
import SwaggerUI from 'swagger-ui-dist/swagger-ui-es-bundle.js'

SwaggerUI({ dom_id: '#docs', url: '/api/openapi.json' })
