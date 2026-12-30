<?php
/**
 * Plugin Name: Roof measurement request
 * Description: Shows the request form with the shortcode [roof_measurement], and proves that this website is yours.
 * Version: 1.0
 * Requires PHP: 7.4
 */

if (!defined('ABSPATH')) {
    exit;
}

const ROOF_MEASUREMENT_ADDRESS = '%ADDRESS%';
const ROOF_MEASUREMENT_KEY = '%KEY%';
const ROOF_MEASUREMENT_PROOF = '%PROOF%';

add_shortcode('roof_measurement', function () {
    return sprintf(
        '<script src="%s" data-key="%s"></script>',
        esc_url(ROOF_MEASUREMENT_ADDRESS . '/api/public/embed.js'),
        esc_attr(ROOF_MEASUREMENT_KEY)
    );
});

// The file that proves the domain, without having to upload it.
add_action('init', function () {
    $path = parse_url($_SERVER['REQUEST_URI'] ?? '', PHP_URL_PATH);
    if ($path === '/.well-known/roof-verify.txt') {
        header('Content-Type: text/plain; charset=utf-8');
        header('Cache-Control: no-store');
        echo ROOF_MEASUREMENT_PROOF;
        exit;
    }
}, 0);
